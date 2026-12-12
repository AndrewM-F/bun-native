// Prototype: created and reopened file handles are checked before any execution
// or delete disposition. This file is not yet wired into a consumer.
using System;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using Microsoft.Win32.SafeHandles;

public static class CleanupBootstrap
{
    const uint GenericRead = 0x80000000, GenericWrite = 0x40000000, Delete = 0x00010000;
    const uint ShareRead = 1, CreateNew = 1, OpenExisting = 3;
    const uint AttributeNormal = 0x80, AttributeReparsePoint = 0x400, OpenReparsePoint = 0x00200000;
    const int FileAttributeTagInfo = 9, FileIdInfo = 18, FileDispositionInfo = 4;

    [StructLayout(LayoutKind.Sequential)]
    struct IdInfo {
        public ulong Volume;
        [MarshalAs(UnmanagedType.ByValArray, SizeConst = 16)] public byte[] Id;
    }
    [StructLayout(LayoutKind.Sequential)]
    struct TagInfo { public uint Attributes; public uint Tag; }
    [StructLayout(LayoutKind.Sequential)]
    struct Disposition { public byte DeleteFile; }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true, ExactSpelling = true)]
    static extern SafeFileHandle CreateFileW(string path, uint access, uint share, IntPtr security,
        uint creation, uint flags, IntPtr template);
    [DllImport("kernel32.dll", EntryPoint = "GetFileInformationByHandleEx", SetLastError = true)]
    static extern bool GetId(SafeFileHandle handle, int kind, out IdInfo data, uint length);
    [DllImport("kernel32.dll", EntryPoint = "GetFileInformationByHandleEx", SetLastError = true)]
    static extern bool GetTag(SafeFileHandle handle, int kind, out TagInfo data, uint length);
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool SetFileInformationByHandle(SafeFileHandle handle, int kind, ref Disposition data, uint length);
    [DllImport("kernel32.dll")]
    static extern IntPtr GetCurrentProcess();
    [DllImport("kernel32.dll", SetLastError = true)]
    static extern bool DuplicateHandle(IntPtr sourceProcess, SafeFileHandle source, IntPtr targetProcess,
        out SafeFileHandle target, uint desiredAccess, bool inherit, uint options);
    static SafeFileHandle Duplicate(SafeFileHandle handle) {
        SafeFileHandle copy;
        IntPtr process = GetCurrentProcess();
        if (!DuplicateHandle(process, handle, process, out copy, 0, false, 2)) throw new Win32Exception(Marshal.GetLastWin32Error());
        return copy;
    }

    static SafeFileHandle Open(string path, uint access, uint creation) {
        SafeFileHandle handle = CreateFileW(path, access, ShareRead, IntPtr.Zero, creation,
            AttributeNormal | OpenReparsePoint, IntPtr.Zero);
        if (handle.IsInvalid) { int error = Marshal.GetLastWin32Error(); handle.Dispose(); throw new Win32Exception(error); }
        return handle;
    }
    static IdInfo Identity(SafeFileHandle handle) {
        IdInfo id;
        if (!GetId(handle, FileIdInfo, out id, (uint)Marshal.SizeOf(typeof(IdInfo)))) throw new Win32Exception(Marshal.GetLastWin32Error());
        return id;
    }
    static bool Same(IdInfo a, IdInfo b) {
        if (a.Volume != b.Volume || a.Id == null || b.Id == null || a.Id.Length != 16 || b.Id.Length != 16) return false;
        int diff = 0; for (int i = 0; i < 16; i++) diff |= a.Id[i] ^ b.Id[i]; return diff == 0;
    }
    static void RequireRegular(SafeFileHandle handle) {
        TagInfo tag;
        if (!GetTag(handle, FileAttributeTagInfo, out tag, (uint)Marshal.SizeOf(typeof(TagInfo)))) throw new Win32Exception(Marshal.GetLastWin32Error());
        if ((tag.Attributes & AttributeReparsePoint) != 0) throw new InvalidOperationException("staged path is a reparse point");
    }
    static string Hash(Stream stream) {
        stream.Position = 0;
        using (SHA256 hash = SHA256.Create()) return BitConverter.ToString(hash.ComputeHash(stream)).Replace("-", "");
    }
    static void MarkDelete(SafeFileHandle handle) {
        Disposition disposition = new Disposition { DeleteFile = 1 };
        if (!SetFileInformationByHandle(handle, FileDispositionInfo, ref disposition, (uint)Marshal.SizeOf(typeof(Disposition))))
            throw new Win32Exception(Marshal.GetLastWin32Error());
    }

    public static int Run(string staged, byte[] helper, string expectedHash, byte[] request) {
        return RunCore(staged, helper, expectedHash, request, null);
    }
#if TEST
    public static int RunForTest(string staged, byte[] helper, string expectedHash, byte[] request, Action gap) {
        return RunCore(staged, helper, expectedHash, request, gap);
    }
#endif
    static int RunCore(string staged, byte[] helper, string expectedHash, byte[] request, Action gap) {
        if (!Path.IsPathRooted(staged) || helper == null || helper.Length == 0 || helper.Length > 8 * 1024 * 1024 ||
            request == null || request.Length > 13 + 32767 * 2 || expectedHash == null || expectedHash.Length != 64)
            throw new ArgumentException("invalid bounded bootstrap input");
        IdInfo original;
        // CreateNew prevents adopting or overwriting an existing name. If writing
        // fails, dispose that exact new file object, never a fresh path lookup.
        using (SafeFileHandle writer = Open(staged, GenericRead | GenericWrite | Delete, CreateNew)) {
            bool complete = false;
            try {
                using (FileStream file = new FileStream(Duplicate(writer), FileAccess.ReadWrite)) {
                    file.Write(helper, 0, helper.Length); file.Flush(true);
                    original = Identity(writer);
                    if (!String.Equals(Hash(file), expectedHash, StringComparison.OrdinalIgnoreCase)) throw new InvalidOperationException("helper digest mismatch");
                    complete = true;
                }
            } finally {
                if (!complete) MarkDelete(writer);
            }
        }
        if (gap != null) gap();
        // Do not mark DeleteOnClose before identity validation: the reopened
        // path may name someone else's file. OPEN_REPARSE_POINT prevents following
        // a substituted final symlink; file ID rejects a regular/hardlink swap.
        using (SafeFileHandle reader = Open(staged, GenericRead | Delete, OpenExisting)) {
            RequireRegular(reader);
            if (!Same(original, Identity(reader))) throw new InvalidOperationException("staged file identity changed");
            try {
                using (FileStream file = new FileStream(Duplicate(reader), FileAccess.Read)) {
                    if (!String.Equals(Hash(file), expectedHash, StringComparison.OrdinalIgnoreCase)) throw new InvalidOperationException("helper digest mismatch");
                    ProcessStartInfo info = new ProcessStartInfo(staged, "--stdin-v1") {
                        UseShellExecute = false, CreateNoWindow = true,
                        RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
                    };
                    using (Process child = Process.Start(info)) {
                        if (child == null) throw new InvalidOperationException("helper did not start");
                        child.StandardInput.BaseStream.Write(request, 0, request.Length);
                        // The request is binary. Closing the StreamWriter can
                        // emit an encoding preamble after the raw frame.
                        child.StandardInput.BaseStream.Close();
                        if (!child.WaitForExit(30000)) { child.Kill(); child.WaitForExit(); throw new TimeoutException("cleanup helper timed out"); }
                        string output = child.StandardOutput.ReadToEnd();
                        string error = child.StandardError.ReadToEnd();
                        if (output.Length > 4096 || error.Length > 4096) throw new InvalidOperationException("helper output exceeded bound");
                        Console.Write(output); if (error.Length != 0) Console.Error.Write(error);
                        return child.ExitCode;
                    }
                }
            } finally { MarkDelete(reader); }
        }
    }
}
