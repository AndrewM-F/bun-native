// Diagnostic-only bounded unwind for an append with no current visitor cell.
// A stack is associated with a cell, not proof that the cell is a root.
#include <atomic>
extern "C" bool BNCollectorTraceActive();
extern "C" __declspec(noinline) void BNCollectorTraceParentStack(const void* cell)
{
    if (!cell || !BNCollectorTraceActive())
        return;
    static std::atomic<uintptr_t> next { 0 };
    const auto id = next.fetch_add(1, std::memory_order_relaxed) + 1;
    if (!id)
        return;
    BNCollectorTraceRecord(18, reinterpret_cast<const void*>(id), cell);
    ULONG_PTR low = 0, high = 0;
    GetCurrentThreadStackLimits(&low, &high);
    CONTEXT context {};
    RtlCaptureContext(&context);
    for (unsigned i = 0; i < 24; ++i) {
        const auto start = context.Rsp;
        const auto pc = context.Rip;
        if (!pc || start < low || start >= high)
            break;
        BNCollectorTraceRecord(19, reinterpret_cast<const void*>(id), reinterpret_cast<const void*>(pc));
        DWORD64 imageBase = 0;
        auto* entry = RtlLookupFunctionEntry(pc, &imageBase, nullptr);
        if (!entry || !imageBase)
            break;
        BNCollectorTraceRecord(20, reinterpret_cast<const void*>(pc), reinterpret_cast<const void*>(imageBase));
        void* handler = nullptr;
        DWORD64 establisher = 0;
        RtlVirtualUnwind(UNW_FLAG_NHANDLER, imageBase, pc, entry, &context, &handler, &establisher, nullptr);
        if (context.Rsp <= start || context.Rsp > high)
            break;
    }
}
