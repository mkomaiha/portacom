"""DirectX Shader Compiler from Python, on Windows, Linux and macOS.

    import portacom_dxc

    result = portacom_dxc.compile(source, "ps_6_0")         # raises CompileError on errors
    result.object                                            # DXIL container, bytes

    compiler = portacom_dxc.Compiler()                       # reuse for many shaders
    compiler.compile(source, "cs_6_6", entry="CSMain", defines={"N": "64"},
                     includes={"common.hlsli": "..."}, args=["-O3"])
    compiler.disassemble(result.object)

The whole COM API is in portacom_dxc.dxc (the generated bindings), with
portacom_dxc.ABI, how DXC built off Windows differs from the Windows ABI.

The library is found from $DXC_LIBRARY, then the system's library search
(dxcompiler.dll, libdxcompiler.so, libdxcompiler.dylib), then the Vulkan SDK
($VULKAN_SDK) and the Windows SDK; or call load("/path/to/library").

Off Windows, DXC changed its ABI in microsoft/DirectXShaderCompiler#9149
(BOOL, LONG and ULONG became 32 bits).  Importing portacom_dxc asks the DXC
that it would load for its commit count and picks LEGACY_ABI or CURRENT_ABI;
set $PORTACOM_DXC_ABI to "legacy" or "current" to choose, and $DXC_LIBRARY
(rather than load(path)) when the library is not the one found by default.
"""

import ctypes
import glob
import os
import sys
import uuid

import portacom
from portacom import COMError, ComObject

# DXC off Windows in every release so far (include/dxc/WinAdapter.h):
# BOOL is C++ bool (1 byte), and LONG/ULONG are long (8 bytes on 64-bit Linux
# and macOS) where the metadata says Int32/UInt32 without a typedef name.
# DXC's own headers use LONG/ULONG only for AddRef/Release (read as 32 bits,
# which is harmless: the count is in the low half of the register); the
# overrides are WinAdapter's ISequentialStream, which the bindings include
# for IDxcLibrary's IStream.
LEGACY_ABI = portacom.Abi(
    "dxc-legacy",
    typedefs={"BOOL": ctypes.c_bool},
    overrides={
        "ISequentialStream.Read.cb": ctypes.c_ulong,
        "ISequentialStream.Read.pcbRead": portacom.Ptr(ctypes.c_ulong),
        "ISequentialStream.Write.cb": ctypes.c_ulong,
        "ISequentialStream.Write.pcbWritten": portacom.Ptr(ctypes.c_ulong),
    },
)

# DXC off Windows since microsoft/DirectXShaderCompiler#9149, which takes the
# Windows types from DirectX-Headers: BOOL, LONG and ULONG are 32 bits, as the
# metadata says.  Only the allocator still differs from Windows.
CURRENT_ABI = portacom.Abi("dxc")

# In both, BSTRs and task memory are the Windows layout on malloc/free, which
# is the default allocator.  On Windows DXC follows the metadata, and
# use_abi() binds WINDOWS there.

# git rev-list --count of #9149's merge commit, which IDxcVersionInfo2 reports
# for every build from git (release builds included); v1.9.2609 is 5512
_CURRENT_ABI_COMMIT_COUNT = 5626
_CLSID_DxcCompiler = uuid.UUID("73e22d93-e6ce-47f3-b5bf-f0664f39c1b0").bytes_le
_IID_IDxcVersionInfo2 = uuid.UUID("fb6904c4-42f0-4b62-9c46-983af7da7c83").bytes_le
_ABI_NAMES = {"legacy": LEGACY_ABI, "current": CURRENT_ABI}


def _commit_count(library):
    """DXC's commit count, through raw vtable calls rather than the bindings:
    DxcCreateInstance and IDxcVersionInfo2::GetCommitInfo only pass GUIDs,
    UINT32 and char*, which are the same under both ABIs."""
    create = library.DxcCreateInstance
    create.restype = ctypes.c_int32
    create.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(ctypes.c_void_p)]
    obj = ctypes.c_void_p()
    if create(_CLSID_DxcCompiler, _IID_IDxcVersionInfo2, ctypes.byref(obj)) < 0 or not obj:
        return None
    vtable = ctypes.cast(
        ctypes.cast(obj, ctypes.POINTER(ctypes.c_void_p)).contents.value, ctypes.POINTER(ctypes.c_void_p)
    )
    try:
        commit_info = ctypes.CFUNCTYPE(
            ctypes.c_int32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_void_p)
        )(vtable[5])
        count, commit = ctypes.c_uint32(), ctypes.c_void_p()
        if commit_info(obj, ctypes.byref(count), ctypes.byref(commit)) < 0:
            return None
        if commit:
            _libc_free(commit)  # CoTaskMemFree is free() in DXC off Windows
        return count.value or None  # 0: built without git, so unknown
    finally:
        ctypes.CFUNCTYPE(ctypes.c_uint32, ctypes.c_void_p)(vtable[2])(obj)  # Release


def _libc_free(pointer):
    free = ctypes.CDLL(None).free
    free.argtypes = [ctypes.c_void_p]
    free(pointer)


def _abi_of(library):
    """The ABI that a loaded DXC was built with off Windows, or None if unknown."""
    try:
        count = _commit_count(library)
    except AttributeError:  # not DXC: no DxcCreateInstance
        return None
    if count is None:
        return None
    return CURRENT_ABI if count >= _CURRENT_ABI_COMMIT_COUNT else LEGACY_ABI


def _select_abi():
    """$PORTACOM_DXC_ABI ("legacy" or "current"), else the ABI of the DXC that
    load() would find, else LEGACY_ABI, which every DXC release so far uses."""
    name = os.environ.get("PORTACOM_DXC_ABI")
    if name:
        if name not in _ABI_NAMES:
            raise ValueError(f"PORTACOM_DXC_ABI must be one of {', '.join(_ABI_NAMES)}, not {name!r}")
        return _ABI_NAMES[name]
    if portacom.NATIVE_COM:
        return CURRENT_ABI  # use_abi() binds WINDOWS
    for candidate in _candidates():
        try:
            library = portacom.load_library("dxcompiler.dll") if candidate is None else _open(candidate)
        except OSError:
            continue
        return _abi_of(library) or LEGACY_ABI  # the first one that loads is the one load() uses
    return LEGACY_ABI


__version__ = "0.1.0"
__all__ = [
    "ABI",
    "LEGACY_ABI",
    "CURRENT_ABI",
    "dxc",
    "load",
    "windows_sdk_libraries",
    "Compiler",
    "CompileResult",
    "CompileError",
    "compile",
    "disassemble",
    "version",
]

_loaded = None


def _candidates():
    path = os.environ.get("DXC_LIBRARY")
    if path:
        yield path
    yield None  # portacom's own search for dxcompiler.dll
    sdk = os.environ.get("VULKAN_SDK")
    if sdk:
        for sub in ("lib", "Lib", "Bin", "bin"):
            for name in ("libdxcompiler.so", "libdxcompiler.dylib", "dxcompiler.dll"):
                yield os.path.join(sdk, sub, name)
    yield from windows_sdk_libraries()


def windows_sdk_libraries():
    """dxcompiler.dll from the installed Windows 10/11 SDKs, newest first."""
    if sys.platform != "win32":
        return []
    program_files = os.environ.get("ProgramFiles(x86)") or os.environ.get("ProgramFiles", "")
    root = os.environ.get("WindowsSdkDir") or os.path.join(program_files, "Windows Kits", "10")
    pattern = os.path.join(root, "bin", "10.*", portacom.ARCH, "dxcompiler.dll")

    def version(path):  # ...\bin\10.0.26100.0\x64\dxcompiler.dll -> (10, 0, 26100, 0)
        folder = os.path.basename(os.path.dirname(os.path.dirname(path)))
        return tuple(int(part) for part in folder.split(".") if part.isdigit())

    return sorted(glob.glob(pattern), key=version, reverse=True)


def _open(path):
    return ctypes.WinDLL(str(path)) if portacom.NATIVE_COM else ctypes.CDLL(str(path))


# The bindings' types are fixed when they are imported, so the ABI is chosen
# from the DXC that load() would find, before importing them.
ABI = _select_abi()
portacom.use_abi("portacom_dxc._bindings", ABI)

from ._bindings.Windows.Win32.Graphics.Direct3D import Dxc as dxc  # noqa: E402


def load(path=None):
    """Load DXC (from path, or found as described above); returns the path or name used.
    Loading another library later switches to it, if it was built with the same ABI."""
    global _loaded
    if path is not None:
        library = _open(path)
        found = None if portacom.NATIVE_COM or os.environ.get("PORTACOM_DXC_ABI") else _abi_of(library)
        if found is not None and found is not ABI:
            name = next(key for key, abi in _ABI_NAMES.items() if abi is found)
            raise RuntimeError(
                f"{path} was built with {found!r}, but portacom_dxc was imported with {ABI!r}; "
                f"set DXC_LIBRARY={path} or PORTACOM_DXC_ABI={name} before importing portacom_dxc"
            )
        portacom.register_library("dxcompiler.dll", library)  # registered only once it loads
        _loaded = str(path)
        return _loaded
    if _loaded is not None:
        return _loaded
    errors = []
    for candidate in _candidates():
        try:
            if candidate is None:
                portacom.load_library("dxcompiler.dll")
            else:
                portacom.register_library("dxcompiler.dll", _open(candidate))
            _loaded = candidate or "dxcompiler.dll"
            return _loaded
        except OSError as e:
            errors.append(str(e).splitlines()[0])
    raise OSError(
        "DirectX Shader Compiler not found; set DXC_LIBRARY or call portacom_dxc.load(path):\n  " + "\n  ".join(errors)
    )


class CompileError(Exception):
    """The shader did not compile; .errors has DXC's diagnostics."""

    def __init__(self, errors, hresult):
        self.errors = errors
        self.hresult = hresult
        super().__init__(errors.strip() or f"compilation failed: 0x{hresult & 0xFFFFFFFF:08X}")


class CompileResult:
    """What a compilation produced.  Outputs are bytes (None when not produced)."""

    def __init__(self, result):
        self._result = result
        self.status = result.GetStatus()
        self.errors = _text(_output(result, dxc.DXC_OUT_ERRORS, dxc.IDxcBlobUtf8)) or ""
        self.object = _bytes(_output(result, dxc.DXC_OUT_OBJECT, dxc.IDxcBlob))
        self.pdb = _bytes(_output(result, dxc.DXC_OUT_PDB, dxc.IDxcBlob))
        self.reflection = _bytes(_output(result, dxc.DXC_OUT_REFLECTION, dxc.IDxcBlob))
        self.hash = _bytes(_output(result, dxc.DXC_OUT_SHADER_HASH, dxc.IDxcBlob))
        self.text = _text(_output(result, dxc.DXC_OUT_HLSL, dxc.IDxcBlobUtf8)) or _text(
            _output(result, dxc.DXC_OUT_DISASSEMBLY, dxc.IDxcBlobUtf8)
        )

    @property
    def ok(self):
        return self.status >= 0

    def __repr__(self):
        size = len(self.object) if self.object else 0
        return f"<CompileResult {'ok' if self.ok else 'failed'}, {size} bytes, {len(self.errors)} chars of diagnostics>"


def _output(result, kind, interface):
    if not result.HasOutput(kind):
        return None
    blob, _name = result.GetOutput(kind, interface)
    return blob


def _bytes(blob):
    if blob is None:
        return None
    import ctypes

    size = blob.GetBufferSize()
    return ctypes.string_at(blob.GetBufferPointer(), size) if size else None


def _text(blob):
    if blob is None:
        return None
    return (blob.GetStringPointer().value or b"").decode("utf-8", "replace")


class _Includes(ComObject):
    """An IDxcIncludeHandler over a dict, a callable and/or directories."""

    _interfaces_ = (dxc.IDxcIncludeHandler,)

    def __init__(self, utils, includes, include_dirs):
        self.utils = utils
        self.includes = includes or {}
        self.include_dirs = list(include_dirs or [])
        self.loaded = []

    def LoadSource(self, filename):
        name = filename.replace("\\", "/")
        while name.startswith("./"):
            name = name[2:]
        source = None
        if callable(self.includes):
            source = self.includes(name)
        else:
            for key in (name, os.path.basename(name)):
                if key in self.includes:
                    source = self.includes[key]
                    break
        if source is None:
            for directory in self.include_dirs:
                path = os.path.join(directory, name)
                if os.path.isfile(path):
                    with open(path, "rb") as f:
                        source = f.read()
                    break
        if source is None:
            raise COMError(0x80070002, description=f"include not found: {filename}")
        if isinstance(source, str):
            source = source.encode("utf-8")
        self.loaded.append(name)
        return self.utils.CreateBlob(source, dxc.DXC_CP_UTF8)


def _buffer(source):
    import ctypes

    if isinstance(source, str):
        source = source.encode("utf-8")
    keep = ctypes.create_string_buffer(source, len(source))
    buffer = dxc.DxcBuffer(ctypes.addressof(keep), len(source), dxc.DXC_CP_UTF8)
    return buffer, keep


class Compiler:
    """An IDxcCompiler3 and IDxcUtils, to compile many shaders with."""

    def __init__(self, library=None):
        load(library)
        self.utils = dxc.DxcCreateInstance(dxc.CLSID_DxcUtils, dxc.IDxcUtils)
        self.compiler = dxc.DxcCreateInstance(dxc.CLSID_DxcCompiler, dxc.IDxcCompiler3)

    def compile(
        self,
        source,
        profile,
        entry="main",
        args=(),
        defines=None,
        includes=None,
        include_dirs=None,
        name="shader.hlsl",
        check=True,
    ):
        """Compile HLSL source (str or bytes) for a target profile ("ps_6_0").

        includes: {name: source} or a callable(name) -> source or None, for
        #include; include_dirs: directories searched after them.  With
        neither, DXC's own handler reads files relative to the current
        directory.  args: more dxc command-line arguments.  check: raise
        CompileError when compilation fails (else see result.ok/errors).
        """
        arguments = [name, "-T", profile]
        if entry:
            arguments += ["-E", entry]
        for key, value in (defines or {}).items():
            arguments.append(f"-D{key}" if value is None else f"-D{key}={value}")
        arguments += list(args)
        if includes is None and include_dirs is None:
            handler = self.utils.CreateDefaultIncludeHandler()
        else:
            handler = _Includes(self.utils, includes, include_dirs)
        buffer, keep = _buffer(source)
        result = CompileResult(self.compiler.Compile(buffer, arguments, handler, dxc.IDxcResult))
        del keep
        if check and not result.ok:
            raise CompileError(result.errors, result.status)
        return result

    def disassemble(self, blob):
        """Text of a compiled DXIL container (bytes)."""
        buffer, keep = _buffer(blob)
        buffer.Encoding = 0
        result = self.compiler.Disassemble(buffer, dxc.IDxcResult)
        text = _text(_output(result, dxc.DXC_OUT_DISASSEMBLY, dxc.IDxcBlobUtf8))
        del keep
        if result.GetStatus() < 0:
            raise CompileError(_text(_output(result, dxc.DXC_OUT_ERRORS, dxc.IDxcBlobUtf8)) or "", result.GetStatus())
        return text

    def version(self):
        """(major, minor, commit count, commit hash) of the loaded DXC."""
        info = self.compiler.QueryInterface(dxc.IDxcVersionInfo)
        major, minor = info.GetVersion()
        info2 = info.query(dxc.IDxcVersionInfo2)
        if info2 is None:
            return major, minor, None, None
        count, commit = info2.GetCommitInfo()  # a char* in task memory
        address = ctypes.cast(commit, ctypes.c_void_p).value
        try:
            text = ctypes.string_at(address).decode("ascii", "replace") if address else None
        finally:
            portacom.free_task_memory(commit, dxc._abi)
        return major, minor, count, text


_default = None


def _compiler():
    global _default
    if _default is None:
        _default = Compiler()
    return _default


def compile(source, profile, **kwargs):
    """Compile with a shared Compiler; see Compiler.compile."""
    return _compiler().compile(source, profile, **kwargs)


def disassemble(blob):
    return _compiler().disassemble(blob)


def version():
    return _compiler().version()
