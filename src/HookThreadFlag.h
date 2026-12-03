#pragma once
#include <windows.h>

// Some early-startup threads do not yet have the loader's static TLS array.
class HookThreadFlag {
    DWORD slot = TLS_OUT_OF_INDEXES;
public:
    bool initialize() { slot = TlsAlloc(); return slot != TLS_OUT_OF_INDEXES; }
    ~HookThreadFlag() { if (slot != TLS_OUT_OF_INDEXES) TlsFree(slot); }
    bool active() const {
        DWORD saved = GetLastError();
        bool result = TlsGetValue(slot) != nullptr;
        SetLastError(saved);
        return result;
    }
    bool set(bool enabled) const {
        DWORD saved = GetLastError();
        BOOL result = TlsSetValue(slot, enabled ? reinterpret_cast<void*>(1) : nullptr);
        SetLastError(saved);
        return result != FALSE;
    }
};
