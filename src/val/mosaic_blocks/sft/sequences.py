"""Shell-only programming, primitive mappings and mapper-owned replay sequences."""
from sft.model import context, pack, required
from sft.transaction import SftItem, INPUTS
from tile_shell.model import number, crc32c
from tile_shell.sequences import TileShellSequence

class SftSequence(TileShellSequence):
    def __init__(self, config):
        super().__init__(config)
        self.base = {n:self.base.get(n,0) for n in INPUTS}
        self.base.update(i_rstb=1,i_cfg_rstb=1,i_body_power_good=1)
        self.active=None

    async def cycle(self, label='idle', *, core_edge=True, cfg_edge=None, fault=None, **ports):
        self.index += 1
        import os
        if os.getenv('SFT_DEBUG_CYCLES'):
            print(self.index, label, flush=True)
        auto = dict(i_body_save_done=number(self.last.get('o_body_save', '0')) or 0,
                    i_body_restore_done=number(self.last.get('o_body_restore', '0')) or 0,
                    i_body_isolation_ack=number(self.last.get('o_body_isolate', '0')) or 0)
        if 'o_body_power_enable' in self.last:
            auto['i_body_power_good'] = number(self.last['o_body_power_enable'])
        item = SftItem(f'{label}_{self.index}', self.base | auto | ports,
            cfg_edge=(self.index % 3 != 0) if cfg_edge is None else cfg_edge,
            core_edge=core_edge, phase=self.index % 2, fault=fault)
        await self.start_item(item)
        await self.finish_item(item)
        self.last = item.post
        for domain, raw in item.edges.items():
            p = {n: number(v) for n, v in raw.items()}
            if domain == 'cfg' or domain == 'core' and not self.c.CONFIG_ASYNC:
                if p['o_cfg_response_valid'] and p['i_cfg_response_ready']:
                    self.responses[p['o_cfg_response_tag']] = p
            if domain == 'core' and p['o_runtime_response_valid'] and p['i_runtime_response_ready']:
                self.runtime_responses[p['o_runtime_response_tag']] = p
        return item

    async def reset(self, cfg_only=False, fault=None):
        self.base['i_data_in_valid'] = 0
        self.base['i_predicate_in_valid'] = 0
        await super().reset(cfg_only, fault)
        if self.active:
            self.active['contexts'].clear()

    async def cfg_response(self, tag):
        for _ in range(20000):
            if tag in self.responses:
                return self.responses.pop(tag)
            await self.cycle()
        raise AssertionError(f'Configuration response timeout, tag {tag}')

    async def debug(self, address, *, owner=5, expected=None, error=False):
        for _ in range(100):
            item = await self.cycle('debug', i_debug_request_valid=1,
                i_debug_request_owner_id=owner, i_debug_request_address=address,
                i_debug_response_ready=0)
            if number(item.edges['core']['o_debug_request_ready']):
                break
        else:
            raise AssertionError('Debug request timed out')
        for _ in range(50):
            await self.cycle('debug_wait', i_debug_response_ready=0)
            if number(self.last['o_debug_response_valid']):
                break
        else:
            raise AssertionError('Debug response timed out')
        value = number(self.last['o_debug_response_read_data'])
        assert bool(number(self.last['o_debug_response_error'])) == error
        if expected is not None:
            assert value == expected, ('counter', address, value, expected)
        await self.idle(3, i_debug_response_ready=0)
        await self.cycle('unknown_debug_ready', i_debug_response_ready='x')
        assert number(self.last['o_debug_response_valid']) == 1
        assert number(self.last['o_debug_response_read_data']) == value
        await self.cycle('debug_accept')
        return value

    def context(self, **changes):
        return context(self.c.parameters, **changes)

    async def provision(self, ctx, cid=0, *, activate=True, error=False):
        image=pack(self.c.parameters,ctx)
        self.active['contexts'][cid]=ctx.copy()
        for word in range(self.c.CONFIG_WORD_COUNT):
            response=await self.cfg(0,cid,word,image >> (64*word) & ((1 << 64)-1))
            assert not number(response['o_cfg_response_error']),response
        crc=crc32c(image.to_bytes(self.c.CONFIG_WORD_COUNT*8,'little'))
        response=await self.cfg(2,cid,crc=crc)
        assert bool(number(response['o_cfg_response_error']))==error,response
        if error:
            self.coverage.hit('validation_rejection')
        elif activate:
            response=await self.cfg(3,cid)
            assert not number(response['o_cfg_response_error']),response
            await self.idle(4)
        return response

    async def setup_case(self,ctx):
        await self.reset()
        assert not number((await self.runtime(0))['o_runtime_response_error'])
        await self.provision(ctx)
        assert number(self.last['o_status_tile_class'])==2
        assert not number((await self.runtime(1))['o_runtime_response_error'])

    async def traffic(self,ctx,values,*,predicates=None,phases=None,complete=True,
                      blocked=0,limit=None,allow_recoverable=False,expected_fatal=None,late=None,
                      early=None,hold=False,gaps=0.0):
        c=self.c
        ports=required(ctx)
        sent={p:0 for p in ports}
        pred_sent=0
        count=len(values)
        version=number(self.last['o_status_context_version'])
        cid=number(self.last['o_status_active_context'])
        identity=cid | version << c.aliases['CI']
        self.active['observed']=[]
        offered={p:False for p in ports}
        for tick in range(limit or 200+count*80):
            valid=payload=metas=0
            for port in ports:
                index=sent[port]
                # Spec 8.18 latency injection: a producer may idle between operands,
                # but an offered operand stays valid and stable until it is accepted.
                if gaps and not offered[port] and self.rng.random()<gaps:
                    continue
                # A late port models a producer whose operand arrives after its partner's.
                if index<count and tick>=(late or {}).get(port,0):
                    offered[port]=True
                    # Preserve valid/data until acceptance, including independent stalls.
                    valid |= 1 << port
                    payload |= (values[index][port] & ((1 << c.SHELL_DATA_WIDTH)-1)) << (port*c.SHELL_DATA_WIDTH)
                    meta=identity | (phases[index] if phases else 0) << 32 | index << 40
                    metas |= meta << (port*c.DATA_METADATA_WIDTH)
            pred_valid=int(ctx['predicate_mode']==1 and pred_sent<count)
            pred=predicates[pred_sent] if predicates and pred_valid else 1
            ready=0 if tick<blocked else self.rng.randrange(1 << c.DATA_OUTPUT_PORTS) if tick%7<3 else (1 << c.DATA_OUTPUT_PORTS)-1
            item=await self.cycle('traffic',i_data_in_valid=valid,i_data_in_payload=payload,
                i_data_in_metadata=metas,i_data_out_ready=ready,
                i_predicate_in_valid=pred_valid,i_predicate_in_payload=pred,
                i_predicate_in_metadata=cid)
            edge={n:number(v) for n,v in item.edges['core'].items()}
            for port in ports:
                taken=bool(valid >> port & edge['o_data_in_ready'] >> port & 1)
                sent[port]+=int(taken)
                offered[port]=offered[port] and not taken
            # Operands accepted before a late partner shows how many entries were held.
            if early and tick==max(late.values())-1:
                assert sent==sent | early,('Held operands',sent,early)
            pred_sent+=int(bool(pred_valid and edge['o_predicate_in_ready']))
            if number(self.last['o_status_fatal_error']):
                assert expected_fatal is not None and number(self.last['o_status_error_code'])==expected_fatal
                assert all(n==count for n in sent.values())
                self.coverage.hit('count_limit')
                await self.idle(4)
                return []
            assert allow_recoverable or not number(self.last['o_status_error']),('status',self.index,ctx,self.last)
            if complete and number(self.last['o_status_execution_state'])==11:
                assert all(n==count for n in sent.values()),sent
                await self.idle(12)
                return self.active['observed'].copy()
            if not complete and (hold or tick>=blocked) and all(n==count for n in sent.values()):
                return self.active['observed'].copy()
        import cocotb
        body=cocotb.top.g_sft.u_body
        print('BODY DEBUG', {n:str(getattr(body,n).value) for n in
            ('enabled','executing','context_change','allow_admission','input_valid','input_ready',
             'input_counts','operands_present','operands_known','issue','request_count','engine_phase',
             'request_pop','dispatch','commit','q','n')},flush=True)
        raise AssertionError(('Traffic timeout',ctx,sent,self.last))

    async def case(self,ctx,values,**kwargs):
        ctx=ctx | {'steps':len(values)}
        await self.setup_case(ctx)
        observed=await self.traffic(ctx,values,**kwargs)
        if kwargs.get('expected_fatal') is None and kwargs.get('complete',True):
            await self.approximation_counters(ctx,len(values))
        return observed

    async def approximation_counters(self,ctx,beats):
        """Spec 6.11.2 SFT counters, predicted independently of the RTL."""
        if not self.c.parameters.get('SUPPORT_PERFORMANCE_COUNTERS',1):return
        op=ctx['operation']
        if 10 <= op <= 15 and ctx['predicate_mode']==0:
            for index,value in {25:beats,26:0,27:0,**{28+m:0 for m in range(4)}}.items():
                await self.debug(0x80+index,expected=value)
            self.coverage.hit('approximation_counters')
            return
        if not 2 <= op <= 6 or ctx['predicate_mode']!=0:
            return
        expected={25:beats*int(op in (2,4,5,6)),
                  26:beats*ctx['degree']*int(op==3),
                  27:beats*ctx['iterations']*int(op in (4,5))}
        for mode in range(4):
            expected[28+mode]=beats*int(ctx['quality']==mode)
        for index,value in expected.items():
            await self.debug(0x80+index,expected=value)
        self.coverage.hit('approximation_counters')

    async def body(self):
        c=self.c
        dmask=(1 << c.SHELL_DATA_WIDTH)-1
        # All scalar operations and both operands, with independently blocked copies.
        for opcode in range(21):
            ctx=self.context(opcode=opcode,source_b=1,signed_data=1,
                saturate=int(bool(c.SUPPORT_SATURATION) and opcode in (0,1,20)),output_mask=(1 << c.DATA_OUTPUT_PORTS)-1)
            values=[(4,2),(-3 & dmask,2),(0,1)]
            if opcode in (6,7,8):values += [(5,c.SHELL_DATA_WIDTH),(-3 & dmask,c.SHELL_DATA_WIDTH+1)]
            if opcode==20:values += [(1 << (c.SHELL_DATA_WIDTH-1),0)]
            await self.case(ctx,values,blocked=18)
        await self.case(self.context(opcode=15,source_b=1,select_condition=1),[(4,7),(0,3)])
        # More operands than the FU pipeline and its queue hold, against a stalling
        # consumer: the readiness offered to the FU must not depend on its valid.
        for op,enable in ((3,c.FU_PROFILE>=1),(4,c.FU_PROFILE>=2),(5,c.FU_PROFILE>=2 and c.ENABLE_RSQRT),(6,c.FU_PROFILE==3)):
            if not enable:continue
            fields={3:dict(degree=min(2,c.POLY_MAX_DEGREE)),6:dict(interpolate=1)}.get(op,dict(quality=2,iterations=2))
            step=max(1,(1 << (c.INPUT_WIDTH-1))//40)
            await self.case(self.context(operation=op,signed_data=1,rounding=1,**fields),[(1+k*step%((1 << (c.INPUT_WIDTH-1))-1),0) for k in range(36)])
        for reduction in range(4):
            packed=sum((n & ((1 << c.REDUCTION_ELEMENT_WIDTH)-1)) << (i*c.REDUCTION_ELEMENT_WIDTH)
                       for i,n in enumerate((-3,2,5,-1)[:c.REDUCTION_LANES]))
            ctx=self.context(operation=7,reduction=reduction,signed_data=1)
            await self.case(ctx,[(packed,0),(packed,0)])
            for empty_policy in range(3):
                await self.case(ctx | {'mask':0,'empty_policy':empty_policy},[(0,0)])
        # One context consumes explicitly phased beats, preserving the same identity.
        ctx=self.context(operation=7,reduction=1,dynamic_phase=1,signed_data=1)
        packed=sum((i+1) << (i*c.REDUCTION_ELEMENT_WIDTH) for i in range(c.REDUCTION_LANES))
        await self.case(ctx,[(packed,0)]*6,phases=[1,2,3,4,5,1])
        if c.FU_PROFILE==2:
            beats=c.MAX_REDUCTION_ELEMENTS//c.REDUCTION_LANES
            one=sum(1 << (i*c.REDUCTION_ELEMENT_WIDTH) for i in range(c.REDUCTION_LANES))
            await self.case(self.context(operation=7,reduction=1,dynamic_phase=1),
                [(one,0)]*(beats+1),phases=[2]+[3]*(beats-1)+[4],expected_fatal=87)
        for bank in range(c.LUT_BANKS):
            ctx=self.context(operation=2,bank=bank,interpolate=int(bool(c.SUPPORT_INTERPOLATION)),rounding=1)
            fraction=1 << (c.LUT_INDEX_FRACTION_WIDTH-1)
            await self.case(ctx,[(0,0),(fraction,0),
                ((1 << (1+c.LUT_ADDRESS_WIDTH+c.LUT_INDEX_FRACTION_WIDTH))-1,0)])
        await self.case(self.context(operation=2,range_error=1),
            [((1 << (1+c.LUT_ADDRESS_WIDTH+c.LUT_INDEX_FRACTION_WIDTH))-1,0)])
        if c.FU_PROFILE:
            await self.case(self.context(operation=1,source_b=1,signed_data=1),[(2,3),(-3 & dmask,4),(0,min(17,(1 << (c.INPUT_WIDTH-1))-1))])
            for degree in range(c.POLY_MAX_DEGREE+1):
                await self.case(self.context(operation=3,degree=degree,bank=degree%c.POLY_BANKS,
                    signed_data=1,rounding=1),[(0,0),(1 << c.INPUT_FRAC_BITS,0),(-min(17,1 << (c.INPUT_WIDTH-1)) & dmask,0)])
        if c.FU_PROFILE>=2:
            for op in (4,5):
                for quality in range(3):
                    await self.case(self.context(operation=op,quality=quality,iterations=quality,
                        rounding=1),[(0,0),(1,0),(1 << c.INPUT_FRAC_BITS,0),(min(17 << c.INPUT_FRAC_BITS,(1 << c.INPUT_WIDTH)-1),0)])
            await self.case(self.context(operation=5,signed_data=1,quality=2,iterations=2,
                epsilon=1),[(-1 & dmask,0),(0,0)])
        if c.FU_PROFILE==3:
            for base in (0,1):
                await self.case(self.context(operation=6,base=base,interpolate=1,rounding=1),
                    [(-256 & dmask,0),(0,0),(256,0),(-4096 & dmask,0),(4096,0)])
        if c.SUPPORT_FUNCTIONS or c.SUPPORT_SOFTMAX:
            await self.function_cases()
        if c.SUPPORT_TRIG:
            await self.trig_cases()
        if c.SUPPORT_FP16 or c.SUPPORT_BF16:
            await self.float_cases()
        else:
            await self.float_rejections()
        for mode in (0,1):
            await self.case(self.context(operation=8,shift=1,rounding=mode,signed_data=1,
                saturate=int(bool(c.SUPPORT_SATURATION))),[(5,0),(-5 & dmask,0),(1 << (c.OUTPUT_WIDTH+2),0)])
        for false_token in range(1+c.SUPPORT_PREDICATED_TOKEN):
            await self.case(self.context(predicate_mode=1,false_token=false_token,write_rf=int(bool(c.SUPPORT_LOCAL_CHAINING)),
                write_acc=int(bool(c.SUPPORT_LOCAL_CHAINING))),[(1,0),(2,0),(3,0)],predicates=[0,1,0])
        await self.case(self.context(operation=9,opcode=0),[(0,0)])
        if c.SUPPORT_LOCAL_CHAINING:
            # Retire each local update before the next queued dependent read.
            ctx=self.context(operation=9,opcode=1,write_acc=1)
            await self.setup_case(ctx | {'terminal':0,'steps':1})
            await self.traffic(ctx,[(7,0)],complete=False)
            await self.idle(40)
            # A fresh context preserves state only with explicit source format/version.
            self.coverage.hit('write_accumulator')
        if c.SYNC_PROFILE==1:
            await self.rdu_cases()
        await self.validation_and_lifecycle()
        await self.temporal_and_replay()
        await self.table_overlap()
        await self.congestion_and_deadlock()
        values=[(self.rng.getrandbits(c.SHELL_DATA_WIDTH),self.rng.getrandbits(c.SHELL_DATA_WIDTH))
                for _ in range(c.random_cycles)]
        await self.case(self.context(opcode=4,source_b=1),values)
        self.coverage.random_cycles=len(values)
        await self.reset()

    def rdu_capacity(self,port):
        allocation=self.c.parameters.get('RDU_ALLOCATION',0)
        total=self.c.RDU_TOTAL_DELAY_ENTRIES
        return allocation >> (8*port) & 255 if allocation else total//2+int(port<total%2)

    async def rdu_cases(self):
        """Spec 8.10.1 SFT RDU: each operand may be delayed up to its allocation."""
        c=self.c
        dmask=(1 << c.SHELL_DATA_WIDTH)-1
        caps=[self.rdu_capacity(p) for p in (0,1)]
        values=[(self.rng.getrandbits(c.SHELL_DATA_WIDTH),self.rng.getrandbits(c.SHELL_DATA_WIDTH))
                for _ in range(12)]
        for port in (0,1):
            if not caps[port]:
                continue
            for delay in sorted({1,caps[port]}):
                ctx=self.context(opcode=4,source_b=1,delays=delay << (8*port))
                await self.case(ctx,values)
                self.coverage.hit('rdu_delay')
                # The undelayed partner arrives later than the delayed operand.
                await self.case(ctx,values,late={1-port:3*delay+5},blocked=4,
                                # A one-entry shell buffer with registered ready holds two items.
                                early={port:delay+(2 if c.INPUT_BUFFER_DEPTH==1 else c.INPUT_BUFFER_DEPTH),1-port:0})
                self.coverage.hit('rdu_skew')
        # Both operands delayed by their whole allocation at once.
        ctx=self.context(opcode=0,source_b=1,signed_data=1,delays=caps[0] | caps[1] << 8)
        await self.case(ctx,[(n,(-n) & dmask) for n in range(9)],late={0:7})
        # Delays beyond an operand's allocation are rejected at validation.
        for port in (0,1):
            if caps[port]<255:
                await self.reset()
                assert not number((await self.runtime(0))['o_runtime_response_error'])
                await self.provision(self.context(opcode=4,source_b=1,
                    delays=(caps[port]+1) << (8*port)),activate=False,error=True)
        self.coverage.hit('rdu_capacity_rejection')

    async def trig_cases(self):
        """Spec 7.5.7 sine/cosine: quadrant boundaries, negative phases and saturation."""
        c=self.c
        dmask=(1 << c.SHELL_DATA_WIDTH)-1
        f=c.INPUT_FRAC_BITS
        from sft.model import sine_coefficients
        degree,fit=sine_coefficients(c.parameters)
        quarter=1 << (f-2)
        limit=(1 << (c.INPUT_WIDTH-1))-1
        phases=[0,1,quarter-1,quarter,quarter+1,2*quarter,3*quarter,4*quarter-1,
                -1,-quarter,-3*quarter-1,limit,-limit-1]
        phases+=[self.rng.randrange(-limit-1,limit+1) for _ in range(8)]
        values=[(x & dmask,0) for x in phases]
        for trig in (1,2):
            ctx=self.context(operation=3,trig=trig,degree=degree,signed_data=1,rounding=1,
                x_min=0,x_max=1 << f)
            ctx['coefficients']=[fit]*c.POLY_BANKS
            await self.case(ctx,values)
            self.coverage.hit(f'trig_{trig}')
        # A most negative polynomial result has no negation: it saturates.
        low=-(1 << (c.OUTPUT_WIDTH-1))
        if -(1 << (c.POLY_COEFFICIENT_WIDTH-1)) <= low:
            ctx=self.context(operation=3,trig=1,degree=0,signed_data=1)
            ctx['coefficients']=[[low]+[0]*c.POLY_MAX_DEGREE]*c.POLY_BANKS
            await self.case(ctx,[((2*quarter) & dmask,0),(0,0)])
            self.coverage.hit('trig_saturation')

    def float_words(self,fmt):
        exp,man={1:(5,10),2:(8,7)}[fmt]
        top=(1 << exp)-1
        words=[0,1 << 15,(top >> 1) << man,(1 << 15) | (top >> 1) << man,
               ((top >> 1)-1) << man | 1 << (man-1),1,(1 << man)-1,
               (top-1) << man | ((1 << man)-1),top << man,(1 << 15) | top << man,
               top << man | 1 << (man-1),((top >> 1)+3) << man | 5]
        return words+[self.rng.getrandbits(16) for _ in range(6)]

    async def float_cases(self):
        """Spec 7.8.1 FP16/BF16 operands and results around the native FUs."""
        c=self.c
        sat=int(bool(c.SUPPORT_SATURATION))
        for fmt in (1,2):
            if not (c.SUPPORT_FP16 if fmt==1 else c.SUPPORT_BF16):
                continue
            values=[(w,0) for w in self.float_words(fmt)]
            name='fp16' if fmt==1 else 'bf16'
            for rounding in (0,1):
                ctx=self.context(operation=2,output_float=fmt,signed_data=1,rounding=rounding,
                    saturate=sat,interpolate=int(bool(c.SUPPORT_INTERPOLATION)))
                await self.case(ctx,[(0,0),(1 << c.LUT_INDEX_FRACTION_WIDTH,0),(3,0)])
            if c.FU_PROFILE:
                for rounding in (0,1):
                    await self.case(self.context(operation=3,input_float=fmt,output_float=fmt,
                        degree=min(2,c.POLY_MAX_DEGREE),signed_data=1,rounding=rounding,
                        saturate=sat),values)
                await self.case(self.context(operation=3,input_float=fmt,degree=1,
                    signed_data=1,rounding=1),values)
                if c.SUPPORT_TRIG:
                    await self.case(self.context(operation=3,input_float=fmt,output_float=fmt,
                        trig=2,degree=1,signed_data=1,rounding=1),values)
            if c.FU_PROFILE>=2:
                for op in (4,5):
                    await self.case(self.context(operation=op,input_float=fmt,output_float=fmt,
                        signed_data=1,quality=2,iterations=2,rounding=1),values)
            if c.FU_PROFILE==3:
                await self.case(self.context(operation=6,input_float=fmt,output_float=fmt,
                    signed_data=1,interpolate=1,rounding=1),values)
            self.coverage.hit(f'{name}_conversion')
        await self.float_rejections()

    async def function_cases(self):
        """Elementary functions 10..14: LOG (three bases), ERF, ATAN2, SIGMOID, TANH."""
        c=self.c
        dmask=(1 << c.SHELL_DATA_WIDTH)-1
        f=c.INPUT_FRAC_BITS
        top=(1 << (c.INPUT_WIDTH-1))-1
        grid=[0,1,-1,1 << (f-1),-(1 << (f-1)),1 << f,-(1 << f),3 << f,-(3 << f),
              (1 << f)+(1 << (f-2)),top,-top-1,7 << (f-1),-(7 << (f-1))]
        grid=[x for x in grid if -top-1 <= x <= top]
        beats=[(x & dmask,0) for x in grid]
        enabled=lambda k:bool(c.SUPPORT_FUNCTIONS >> k & 1)
        if enabled(0):
            positive=[(x & dmask,0) for x in (1,1 << (f-1),1 << f,(1 << f)+(1 << (f-1)),
                      2 << f,5 << f,top,0,-1 & dmask)]
            for base in range(3):
                await self.case(self.context(operation=10,opcode=base,signed_data=1),positive)
            self.coverage.hit('function_log')
        if enabled(1):
            await self.case(self.context(operation=11,signed_data=1),beats)
            self.coverage.hit('function_erf')
        if enabled(2):
            quadrants=[(1 << f,1 << f),(-(1 << f),1 << f),(1 << f,-(1 << f)),(-(1 << f),-(1 << f)),
                (0,0),(0,1 << f),(1 << f,0),(0,-(1 << f)),(top,-top-1),(1,top),(-top-1,-1),(3 << f,5)]
            quadrants=[(y & dmask,x & dmask) for y,x in quadrants if abs(y)<=top+1 and abs(x)<=top+1]
            await self.case(self.context(operation=12,source_b=1,signed_data=1),quadrants)
            self.coverage.hit('function_atan2')
        if enabled(3):
            await self.case(self.context(operation=13,signed_data=1),beats)
            self.coverage.hit('function_sigmoid')
        if enabled(4):
            await self.case(self.context(operation=14,signed_data=1),beats)
            self.coverage.hit('function_tanh')
        if c.SUPPORT_SOFTMAX:
            await self.softmax_cases(beats)
        rejected=[]
        if c.SUPPORT_FUNCTIONS:
            # Back to back requests with a blocked consumer exercise the busy handshake.
            first=next(k for k in range(5) if enabled(k))
            await self.case(self.context(operation=10+first,signed_data=1,source_b=int(first==2)),beats[:6],blocked=18)
            rejected+=[dict(operation=10+first,signed_data=0,datatype=1),
                       dict(operation=10+first,signed_data=1,input_float=1),
                       dict(operation=10+first,signed_data=1,opcode=3)]
        if c.SUPPORT_SOFTMAX:
            rejected+=[dict(operation=15,signed_data=0,datatype=1),
                       dict(operation=15,signed_data=1,opcode=4),
                       dict(operation=15,signed_data=1,input_float=1)]
        else:
            rejected.append(dict(operation=15,signed_data=1))
        rejected+=[dict(operation=10+k,signed_data=1) for k in range(5) if not enabled(k)]
        for change in rejected:
            await self.reset()
            assert not number((await self.runtime(0))['o_runtime_response_error'])
            await self.provision(self.context(**change),error=True)
        self.coverage.hit('function_rejection')
        if c.SUPPORT_SOFTMAX:self.coverage.hit('softmax_rejection')

    async def softmax_cases(self,beats):
        """Row softmax with the fused primitives: CLEAR, EXPSUM over the row, NORM over the row."""
        c=self.c
        dmask=(1 << c.SHELL_DATA_WIDTH)-1
        f=c.INPUT_FRAC_BITS
        top=(1 << (c.INPUT_WIDTH-1))-1
        maximum=min(top,3 << f)
        logits=[x for x in (maximum,maximum-(1 << f),maximum-(1 << (f-1)),maximum-(2 << f),
                maximum-(4 << f),maximum-(1 << (f-2)),maximum,-top-1) if -top-1 <= x <= top]
        def row(op):
            return [((x & dmask),(maximum & dmask)) for x in logits]
        for opcode in (3,):
            await self.case(self.context(operation=15,opcode=opcode,signed_data=1),[(0,0)])
        self.coverage.hit('softmax_clear')
        await self.case(self.context(operation=15,opcode=0,signed_data=1,source_b=1),row(0))
        await self.case(self.context(operation=15,opcode=1,signed_data=1,source_b=1),row(1))
        await self.case(self.context(operation=15,opcode=2,signed_data=1,source_b=1),row(2))
        # A positive difference clamps to exp(0); NORM after CLEAR reports the empty sum.
        await self.case(self.context(operation=15,opcode=0,signed_data=1,source_b=1),
            [(maximum & dmask,(maximum-(1 << f)) & dmask)])
        await self.case(self.context(operation=15,opcode=3,signed_data=1),[(0,0)])
        await self.case(self.context(operation=15,opcode=2,signed_data=1,source_b=1),row(2)[:2])
        # Second row without CLEAR keeps accumulating (the program owns the clear).
        await self.case(self.context(operation=15,opcode=3,signed_data=1),[(0,0)])
        await self.case(self.context(operation=15,opcode=1,signed_data=1,source_b=1),row(1),blocked=18)
        self.coverage.hit('softmax_row')

    async def float_rejections(self):
        """Conversion and trigonometry fields outside the profile fail validation."""
        c=self.c
        fmt=1 if c.SUPPORT_FP16 else 2 if c.SUPPORT_BF16 else 0
        rejected=[dict(operation=3,trig=3),dict(operation=3,input_float=3)]
        if not c.SUPPORT_FP16:rejected.append(dict(operation=3,signed_data=1,input_float=1))
        if not c.SUPPORT_BF16:rejected.append(dict(operation=2,output_float=2))
        if not c.SUPPORT_TRIG:rejected.append(dict(operation=3,trig=1,signed_data=1))
        else:rejected.append(dict(operation=2,trig=1))
        if fmt:
            rejected+=[dict(operation=2,input_float=fmt),dict(operation=8,output_float=fmt),
                       dict(operation=3,input_float=fmt,signed_data=0,datatype=1),
                       dict(operation=0,input_float=fmt,signed_data=1)]
        for change in rejected:
            await self.reset()
            assert not number((await self.runtime(0))['o_runtime_response_error'])
            await self.provision(self.context(**change),error=True)
        self.coverage.hit('float_rejection')

    async def validation_and_lifecycle(self):
        c=self.c
        await self.reset()
        assert not number((await self.runtime(0))['o_runtime_response_error'])
        await self.provision(self.context(operation=255),error=True)
        rejected=await self.cfg(0,owner=4)
        assert number(rejected['o_cfg_response_error'])
        self.coverage.hit('ownership_rejection')
        # Cancel validation while the native image loader still owns a request.
        pending=self.context(operation=2)
        image=pack(c.parameters,pending)
        self.active['contexts'][0]=pending.copy()
        for word in range(c.CONFIG_WORD_COUNT):
            response=await self.cfg(0,0,word,image >> (64*word) & ((1 << 64)-1))
            assert not number(response['o_cfg_response_error'])
        await self.cfg(2,crc=crc32c(image.to_bytes(c.CONFIG_WORD_COUNT*8,'little')),wait=False)
        await self.idle(1)
        assert not number((await self.runtime(5))['o_runtime_response_error'])
        await self.idle(8)
        await self.provision(self.context())
        self.coverage.hit('validation_cancel')
        rejected=await self.cfg(0)
        assert number(rejected['o_cfg_response_error'])
        self.coverage.hit('package_isolation')
        # A read of uninitialized owner-private state may produce no successful result.
        await self.setup_case(self.context(operation=9,opcode=3))
        await self.idle(30)
        assert number(self.last['o_status_fatal_error'])==1,self.last
        self.coverage.hit('source_rejection')
        ctx=self.context(steps=4,terminal=0)
        await self.setup_case(ctx)
        await self.traffic(ctx,[(7,0)],complete=False)
        await self.idle(40)
        assert not number((await self.runtime(2))['o_runtime_response_error'])
        assert number(self.last['o_status_execution_state'])==9
        await self.idle(10)
        assert not number((await self.runtime(3))['o_runtime_response_error'])
        self.coverage.hit('suspend_resume')
        await self.traffic(ctx,[(8,0),(9,0),(10,0)],complete=False)
        await self.idle(90)
        value=await self.debug(0x80)
        # Without performance counters the counter address answers zero.
        assert value>=4 if self.c.parameters.get('SUPPORT_PERFORMANCE_COUNTERS',1) else value==0,value
        self.coverage.hit('counters')
        assert not number((await self.runtime(4))['o_runtime_response_error'])
        await self.idle(20)
        assert number(self.last['o_status_quiescent'])==1
        self.coverage.hit('drain')
        assert not number((await self.runtime(5))['o_runtime_response_error'])
        self.coverage.hit('terminate')
        # Drain a prefix with reservations in both shell and body queues.
        await self.setup_case(self.context(steps=32,terminal=0))
        identity=number(self.last['o_status_context_version']) << c.aliases['CI']
        self.base['i_data_out_ready']=0
        accepted=0
        for tick in range(12):
            item=await self.cycle(i_data_in_valid=1,i_data_in_payload=11,
                i_data_in_metadata=identity)
            accepted+=int(bool(number(item.edges['core']['o_data_in_ready']) & 1))
        assert accepted>0
        tag=await self.runtime(4,wait=False)
        await self.idle(5)
        self.base['i_data_out_ready']=(1 << c.DATA_OUTPUT_PORTS)-1
        for _ in range(250):
            await self.cycle()
            if tag in self.runtime_responses:break
        else:raise AssertionError('Busy drain failed to retire accepted shell operands')
        assert not number(self.runtime_responses.pop(tag)['o_runtime_response_error'])
        await self.idle(16)
        assert number(self.last['o_status_quiescent'])==1
        self.coverage.hit('busy_drain')
        await self.setup_case(self.context(steps=8))
        identity=number(self.last['o_status_context_version']) << c.aliases['CI']
        for _ in range(12):
            await self.cycle(i_data_in_valid=1,i_data_in_payload=2,
                i_data_in_metadata=identity,i_data_out_ready=0)
        assert number(self.last['o_status_busy'])
        await self.reset()
        assert number(self.last['o_data_out_valid'])==0
        self.coverage.hit('reset_pending')
        # Unknown reset and ready pause ownership; neither is an implicit flush.
        ctx=self.context(steps=4)
        await self.setup_case(ctx)
        identity=number(self.last['o_status_context_version']) << c.aliases['CI']
        sent=False
        while not sent:
            item=await self.cycle(i_data_in_valid=1,i_data_in_payload=7,
                i_data_in_metadata=identity,i_data_out_ready=0)
            sent=bool(number(item.edges['core']['o_data_in_ready']) & 1)
        await self.idle(8,i_data_out_ready=0)
        await self.idle(3,i_rstb='x',i_data_out_ready=0)
        await self.idle(3,i_data_out_ready='x'*c.DATA_OUTPUT_PORTS)
        await self.idle(12)
        assert number(self.last['o_status_owner_id'])==5
        assert not number(self.last['o_status_fatal_error'])
        await self.traffic(ctx,[(8,0),(9,0),(10,0)],allow_recoverable=True)
        await self.clear()
        self.coverage.hit('unknown_reset')
        self.coverage.hit('unknown_ready')
        # The public shell checks context identity; the body also matches the
        # opaque operation tag across required data operands.
        await self.setup_case(self.context(source_b=1))
        identity=number(self.last['o_status_context_version']) << c.aliases['CI']
        for _ in range(8):
            await self.cycle(i_data_in_valid=3,i_data_in_payload=3,
                i_data_in_metadata=identity | ((identity | (1 << 40)) << c.DATA_METADATA_WIDTH))
        await self.idle(12)
        assert number(self.last['o_status_fatal_error'])==1
        assert number(self.last['o_data_out_valid'])==0
        self.coverage.hit('metadata_rejection')
        await self.reset()
        if c.CONTROL_PROTECTION:
            await self.setup_case(self.context(steps=8))
            await self.cycle(fault=('control',0,3 if c.CONTROL_PROTECTION==2 else 1))
            await self.idle(2)
            await self.cycle(fault=('release',0,0))
            await self.idle(20)
            assert number(self.last['o_status_fatal_error'])==1
            self.coverage.hit('fault_containment')
            await self.reset()

    async def table_overlap(self):
        """Spec 8.6: table slices are per context, so a new table or coefficient set
        loads into an inactive context while the active context keeps using its own."""
        c=self.c
        if c.CONTEXT_DEPTH<2:
            return
        size=1 << c.LUT_ADDRESS_WIDTH
        swapped=[[(bank+5)*29+7*(size-1-i) for i in range(size)] for bank in range(c.LUT_BANKS)]
        top=(1 << (c.LUT_ADDRESS_WIDTH+c.LUT_INDEX_FRACTION_WIDTH))-1
        values=[(i << c.LUT_INDEX_FRACTION_WIDTH & top,0) for i in (0,1,3,size-1)]
        pairs=[(self.context(operation=2,bank=0,steps=len(values)),
                self.context(operation=2,bank=c.LUT_BANKS-1,tables=swapped,steps=len(values)),values)]
        if c.FU_PROFILE:
            coefficients=[[(bank+3) << c.INPUT_FRAC_BITS,*[1]*c.POLY_MAX_DEGREE]
                          for bank in range(c.POLY_BANKS)]
            pairs.append((self.context(operation=3,degree=1,bank=0,signed_data=1,rounding=1),
                          self.context(operation=3,degree=c.POLY_MAX_DEGREE,bank=0,signed_data=1,
                                       rounding=1,coefficients=coefficients,steps=3),
                          [(0,0),(1 << c.INPUT_FRAC_BITS,0),
                           (-min(17,1 << (c.INPUT_WIDTH-1)) & ((1 << c.SHELL_DATA_WIDTH)-1),0)]))
        for current,preload,values in pairs:
            current=current | {'steps':len(values)}
            preload=preload | {'steps':len(values)}
            await self.setup_case(current)
            # Results stay blocked, so context 0 is executing while context 1 loads.
            self.base['i_data_out_ready']=0
            await self.traffic(current,values,complete=False,blocked=10**6,limit=200,hold=True)
            assert number(self.last['o_status_active_context'])==0
            await self.provision(preload,1,activate=False)
            assert number(self.last['o_status_active_context'])==0
            self.base['i_data_out_ready']=(1 << c.DATA_OUTPUT_PORTS)-1
            for _ in range(400):
                await self.cycle()
                if number(self.last['o_status_execution_state'])==11:
                    break
            else:
                raise AssertionError('Active table context did not finish after the overlap')
            await self.idle(12)
            # The preloaded context then runs on the table it loaded.
            assert not number((await self.cfg(3,1))['o_cfg_response_error'])
            await self.idle(4)
            assert not number((await self.runtime(1,context=1))['o_runtime_response_error'])
            await self.traffic(preload,values)
            self.coverage.hit('table_overlap')

    async def congestion_and_deadlock(self):
        """Spec 8.18: randomized producer latency with valid-ready congestion, and
        deadlock-directed starvation of one operand while results are blocked."""
        c=self.c
        dmask=(1 << c.SHELL_DATA_WIDTH)-1
        ctx=self.context(opcode=0,source_b=1,signed_data=1)
        for gaps in (0.3,0.7):
            values=[(self.rng.getrandbits(c.SHELL_DATA_WIDTH),self.rng.getrandbits(c.SHELL_DATA_WIDTH))
                    for _ in range(24)]
            await self.case(ctx,values,gaps=gaps,limit=4000)
        self.coverage.hit('latency_injection')
        # Operand B is withheld long after A fills every buffer and results stay
        # blocked; once B arrives the context must still finish without loss.
        values=[(n,(-n) & dmask) for n in range(1,13)]
        await self.case(ctx,values,late={1:150},blocked=220,limit=4000)
        await self.case(ctx,values,late={0:150},blocked=40,gaps=0.5,limit=4000)
        self.coverage.hit('deadlock_directed')

    async def temporal_and_replay(self):
        c=self.c
        if c.SUPPORT_SPATIAL_TEMPORAL and c.CONTEXT_DEPTH>1:
            await self.reset()
            assert not number((await self.runtime(0))['o_runtime_response_error'])
            rf=bool(c.SUPPORT_LOCAL_CHAINING and c.BYPASS_PROFILE>=1)
            first=self.context(steps=1,terminal=0,advance_context=1,next_context=1,
                immediate=3,write_rf=int(rf),rf_write=0)
            second=self.context(steps=1,source_a=2 if rf else 6,source_b=6,
                immediate=2,output_mask=(1 << c.DATA_OUTPUT_PORTS)-1)
            await self.provision(first,0,activate=True)
            await self.provision(second,1,activate=False)
            await self.idle(5)
            assert not number((await self.runtime(1))['o_runtime_response_error'])
            await self.traffic(first,[(5,0)])
            assert number(self.last['o_status_active_context'])==1
            self.coverage.hit('temporal')
        if c.CONTEXT_DEPTH>=2:
            await self.reset()
            assert not number((await self.runtime(0))['o_runtime_response_error'])
            read=self.context(operation=9,opcode=3)
            write=self.context(operation=9,opcode=1)
            await self.provision(read,0,activate=False)
            write_id=2 if c.CONTEXT_DEPTH>=3 else 1
            await self.provision(write,write_id,activate=False)
            if c.CONTEXT_DEPTH>=3:
                add=self.context(operation=9,opcode=2,steps=2)
                await self.provision(add,1,activate=False)
            for cid,ctx,values in [(write_id,write,[(7,0)]),
                *([(1,add,[(1,0),(3,0)])] if c.CONTEXT_DEPTH>=3 else []),
                (0,read,[(0,0)])]:
                assert not number((await self.cfg(3,cid))['o_cfg_response_error'])
                await self.idle(4)
                assert not number((await self.runtime(1,context=cid))['o_runtime_response_error'])
                await self.traffic(ctx,values)
        # Mapper-owned replay stores each public result in a Python list. Exact
        # SUMSQ is followed by explicit format conversion and optional rsqrt.
        row=[1,2,3,4][:c.REDUCTION_LANES]
        packed=sum(x << (lane*c.REDUCTION_ELEMENT_WIDTH) for lane,x in enumerate(row))
        results=await self.case(self.context(operation=7,reduction=1),[(packed,0)])
        observed=[data for port,data,_ in results if port==0]
        assert observed==[sum(x*x for x in row)],observed
        replay=observed[0]
        await self.case(self.context(operation=8),[(replay,0)])
        if c.FU_PROFILE>=2:
            norm=await self.case(self.context(operation=5,quality=2,iterations=2,rounding=1),
                [(replay << c.INPUT_FRAC_BITS,0)])
            scale=next(data for port,data,_ in norm if port==0)
            products=await self.case(self.context(operation=1,source_b=1),
                [(x << c.INPUT_FRAC_BITS,scale) for x in row])
            values=[(data,0) for port,data,_ in products if port==0]
            await self.case(self.context(operation=8,shift=c.INPUT_FRAC_BITS,rounding=1),values)
        self.coverage.hit('external_replay')
