#pragma once
#include <windows.h>
#include <vector>

// The service checks the account SID on each object transferred by the session.
// The token's default owner can instead be a group, especially for elevated users.
class SessionObjectSecurity {
    SECURITY_DESCRIPTOR descriptor{};
    std::vector<BYTE> user, defaultAcl;
    static bool query(HANDLE token, TOKEN_INFORMATION_CLASS type, std::vector<BYTE>& data) {
        DWORD size = 0;
        GetTokenInformation(token, type, nullptr, 0, &size);
        if (!size) return false;
        data.resize(size);
        return GetTokenInformation(token, type, data.data(), size, &size) != FALSE;
    }
public:
    SECURITY_ATTRIBUTES attributes{sizeof(SECURITY_ATTRIBUTES), &descriptor, FALSE};
    bool initialize() {
        HANDLE token;
        if (!OpenProcessToken(GetCurrentProcess(), TOKEN_QUERY, &token)) return false;
        bool ok = query(token, TokenUser, user) && query(token, TokenDefaultDacl, defaultAcl);
        DWORD err = GetLastError();
        CloseHandle(token);
        if (!ok) { SetLastError(err); return false; }
        PACL acl = reinterpret_cast<TOKEN_DEFAULT_DACL*>(defaultAcl.data())->DefaultDacl;
        if (!acl) { SetLastError(ERROR_INVALID_ACL); return false; }
        return InitializeSecurityDescriptor(&descriptor, SECURITY_DESCRIPTOR_REVISION)
            && SetSecurityDescriptorOwner(&descriptor, reinterpret_cast<TOKEN_USER*>(user.data())->User.Sid, FALSE)
            && SetSecurityDescriptorDacl(&descriptor, TRUE, acl, FALSE);
    }
};
