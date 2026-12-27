`timescale 1ns / 1ps
// Directed and random check of body_clock_root. u_free has the gate off, u_root has it on.
module tb_body_clock_root;
    localparam int CW = 5;
    logic clk = 0, rstb = 0, test = 0, power = 1, isolate = 0, cen = 0, act = 0;
    logic [3:0] state = 0;
    logic [CW-1:0] context_word = 0;
    wire free_clk, root_clk;
    int errors = 0, edges = 0, cut = 0, cycles = 0, seed = 32'h1c6;
    logic model_prev = 1;
    logic reason;
    logic [CW+3:0] model_seen = 'x;
    realtime rose;

    body_clock_root #(.ROOT_CLOCK_GATE(0), .CONTEXT_WIDTH(CW)) u_free (.i_clk(clk), .i_rstb(rstb),
        .i_test_enable(test), .i_power_enable(power), .i_isolate(isolate), .i_clock_enable(cen),
        .i_activity(act), .i_execution_state(state), .i_context(context_word), .o_clk(free_clk));
    body_clock_root #(.ROOT_CLOCK_GATE(1), .CONTEXT_WIDTH(CW)) u_root (.i_clk(clk), .i_rstb(rstb),
        .i_test_enable(test), .i_power_enable(power), .i_isolate(isolate), .i_clock_enable(cen),
        .i_activity(act), .i_execution_state(state), .i_context(context_word), .o_clk(root_clk));

    always #5 clk = ~clk;
    // Inputs move after the rising edge, as the registers of the shell do.
    always @(free_clk or clk) #0.01 if (free_clk !== clk) fail("free clock is not i_clk");
    always @(posedge root_clk) begin edges++; rose = $realtime; end
    always @(negedge root_clk) if ($realtime > 20 && $realtime - rose < 4.99) fail("short clock pulse");
    task fail(input string text);
        begin
            errors = errors + 1;
            if (errors < 20) $display("ERROR %0t %s", $time, text);
        end
    endtask

    // One cycle: the inputs are already set. The edge must exist if and only if the model asks for it.
    task step(input string text);
        logic want;
        int count_q;
        #3;
        reason = !(rstb === 1) || !(isolate === 0) || !(cen === 0) || !(act === 0) ||
            {state, context_word} !== model_seen;
        want = !(test === 0) || (!(power === 0) && (reason || model_prev));
        count_q = edges;
        @(posedge clk); #1;
        cycles++;
        if (want != (edges != count_q)) fail({"clock edge differs: ", text});
        if (!want) cut++;
        model_prev = reason; model_seen = {state, context_word};
    endtask
    task quiet(input int n); cen = 0; act = 0; isolate = 0; power = 1; test = 0; repeat (n) step("quiet"); endtask

    initial begin
        @(posedge clk); #1;
        repeat (4) step("reset");
        rstb = 1; quiet(6);
        if (cut == 0) fail("the gate never closes");
        // Every reason opens the gate in the same cycle and holds it for one more edge.
        cen = 1; step("clock enable"); quiet(4);
        act = 1; step("activity"); quiet(4);
        isolate = 1; step("isolate"); quiet(4);
        state = 7; step("state"); quiet(4);
        context_word = 9; step("context"); quiet(4);
        rstb = 0; step("reset again"); rstb = 1; quiet(4);
        test = 1; step("test"); step("test"); quiet(4);
        // An unknown value must open the gate.
        cen = 1'bx; step("unknown enable"); quiet(4);
        act = 1'bx; step("unknown activity"); quiet(4);
        // No clock while the supply is off, and it comes back with the supply.
        isolate = 1; step("isolate before off"); power = 0; step("off"); step("off"); step("off");
        power = 1; step("on"); quiet(4);
        for (int i = 0; i < 20000; i++) begin
            cen = $urandom(seed) % 4 == 0; act = $urandom % 8 == 0; isolate = $urandom % 32 == 0;
            power = $urandom % 16 != 0; test = $urandom % 64 == 0; rstb = $urandom % 128 != 0;
            if ($urandom % 16 == 0) state = $urandom;
            if ($urandom % 16 == 0) context_word = $urandom;
            step("random");
        end
        if (errors == 0) $display("PASS cycles=%0d edges=%0d cut=%0d", cycles, edges, cut);
        else $display("FAIL errors=%0d", errors);
        $finish;
    end
endmodule
