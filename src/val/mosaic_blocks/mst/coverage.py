"""Coverage is earned from checked transfers and explicit negative scenarios."""
from collections import Counter
from mosaic_uvm.components import CoverageCollector


class MstCoverage(CoverageCollector):
    def build_phase(self):
        super().build_phase()
        self.bins = Counter()
        self.cycles = 0

    def hit(self, name, count=1):
        self.bins[name] += count

    def report(self):
        from mosaic_uvm.tile_selection import selection_report
        if (selected := selection_report(self)) is not None:
            return selected
        required = ['reset', 'context', 'region', 'load', 'store', 'forward',
                    'copy', 'dma', 'bounds', 'duplicate', 'cancel', 'backpressure',
                    'event', 'completion', 'unaligned', 'conversion', 'byte_swap', 'two_dimensional', 'three_dimensional', 'gather', 'scatter', 'circular', 'atomic', 'scatter_add', 'atomic_contention', 'multicast', 'memory_proxy', 'reliable_event', 'chain', 'buffer_roles',
                    'queue_flush', 'timeout', 'suspend_resume', 'terminate_drain', 'counters', 'dma_counters',
                    'rejection_matrix', 'malformed_stream', 'memory_backpressure',
                    'automatic_context', 'concurrent_channels', 'control_protection', 'partial_write', 'out_of_order_response', 'retention', 'cancel_containment',
                    'stale_tag_containment', 'unknown_descriptor', 'copy_stop']
        p = self.config.parameters
        optional = dict(copy='SUPPORT_LOCAL_COPY', copy_stop='SUPPORT_LOCAL_COPY', unaligned='SUPPORT_UNALIGNED',
                        conversion='SUPPORT_ELEMENT_CONVERSION', byte_swap='SUPPORT_ELEMENT_CONVERSION',
                        two_dimensional='SUPPORT_2D', three_dimensional='SUPPORT_3D', gather='SUPPORT_GATHER', scatter='SUPPORT_SCATTER', circular='SUPPORT_CIRCULAR', atomic='SUPPORT_ATOMICS', multicast='SUPPORT_MULTICAST', memory_proxy='SUPPORT_DIRECT_MEMORY_PROXY', cancel='SUPPORT_CANCELLATION',
                        event='SUPPORT_EVENT_START')
        enabled = dict(retention=p['SUPPORT_RETENTION'],
            out_of_order_response=p['MAX_OUTSTANDING_READS'] > 1,
            cancel_containment=p['CANCEL_TIMEOUT_CYCLES'] <= 64, chain=p['SUPPORT_COMMAND_CHAINING'] and p['NUM_EVENTS'] >= 4,
            buffer_roles=p['SUPPORT_DOUBLE_BUFFER'],
            queue_flush=p['SUPPORT_CANCELLATION'] and p['SUPPORT_EVENT_START'],
            suspend_resume=p['SUPPORT_EVENT_START'], timeout=p['TRANSFER_TIMEOUT_CYCLES'] >= 24,
            partial_write=p['MAX_ELEMENT_BYTES'] >= 2,
            concurrent_channels=p['NUM_LOAD_CHANNELS'] >= 2 and p['NUM_STREAM_OUTPUTS'] >= 2,
            control_protection=p['CONTROL_PROTECTION'],
            scatter_add=p['SUPPORT_ATOMICS'] and p['SUPPORT_SCATTER'],
            atomic_contention=p['SUPPORT_ATOMICS'] and p['NUM_STORE_CHANNELS'] >= 2)
        required = [n for n in required if enabled.get(n, True)]
        return dict(status='PASS', parameters=p, random_transactions=self.config.random_cycles,
                    hdl_assertions='NOT_RUN', synthesis='Design Compiler (deferred)', goals={n: bool(self.bins[n]) for n in required if n not in optional or
                         p[optional[n]]}, bins=dict(self.bins), cycles=self.cycles,
                    seed=self.config.seed)
