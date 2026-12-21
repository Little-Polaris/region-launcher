#pragma once
#include <windows.h>
#include <appmodel.h>
#include <shlobj.h>
#include <filesystem>
#include <string>

// Launch the registered desktop entry point with CreateProcess, so the job
// and suspended-thread guarantees still apply before Electron runs.
struct CodexEntry {
    std::wstring package;
    std::wstring alias;
    static constexpr auto family = L"OpenAI.Codex_2p2nqsd0c76g0";

    bool resolve(const std::wstring& image) {
        namespace fs = std::filesystem;
        fs::path path(image);
        auto root = path.parent_path().parent_path();
        if (_wcsicmp(path.filename().c_str(), L"ChatGPT.exe") ||
            _wcsicmp(path.parent_path().filename().c_str(), L"app") ||
            _wcsicmp(root.parent_path().filename().c_str(), L"WindowsApps")) return true;
        auto full = root.filename().wstring();
        WCHAR id[PACKAGE_FAMILY_NAME_MAX_LENGTH + 1];
        UINT32 size = _countof(id);
        if (PackageFamilyNameFromFullName(full.c_str(), &size, id) != ERROR_SUCCESS ||
            _wcsicmp(id, family)) return true;

        WCHAR local[MAX_PATH];
        if (FAILED(SHGetFolderPathW(nullptr, CSIDL_LOCAL_APPDATA, nullptr, SHGFP_TYPE_CURRENT, local))) {
            SetLastError(ERROR_PATH_NOT_FOUND);
            return false;
        }
        package = full;
        alias = (fs::path(local) / L"Microsoft" / L"WindowsApps" / family / L"chatgpt-desktop.exe").wstring();
        return true;
    }

    bool verify(HANDLE process, const std::wstring& expectedImage) const {
        if (package.empty()) return true;
        WCHAR full[PACKAGE_FULL_NAME_MAX_LENGTH + 1], app[APPLICATION_USER_MODEL_ID_MAX_LENGTH + 1];
        UINT32 n = _countof(full), m = _countof(app);
        LONG result = GetPackageFullName(process, &n, full);
        if (result == ERROR_SUCCESS) result = GetApplicationUserModelId(process, &m, app);
        if (result != ERROR_SUCCESS) { SetLastError(result); return false; }
        std::wstring image(32768, 0);
        DWORD len = static_cast<DWORD>(image.size());
        if (!QueryFullProcessImageNameW(process, 0, image.data(), &len)) return false;
        if (_wcsicmp(full, package.c_str()) || _wcsicmp(app, L"OpenAI.Codex_2p2nqsd0c76g0!App") ||
            _wcsicmp(image.c_str(), expectedImage.c_str())) {
            SetLastError(ERROR_INVALID_DATA);
            return false;
        }
        return true;
    }
};
