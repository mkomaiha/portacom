# Changelog

All notable changes to portacom, winmd2py and portacom-dxc. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the packages use
[semantic versioning](https://semver.org/) and are released together.

## [Unreleased]

### Added

- portacom-dxc: `CURRENT_ABI`, for DXC built after
  microsoft/DirectXShaderCompiler#9149, where `BOOL`, `LONG` and `ULONG` are
  32 bits off Windows as in the metadata, and `LEGACY_ABI` for earlier DXC
  (every release so far). Importing `portacom_dxc` picks one from
  the commit count of the DXC it would load; `PORTACOM_DXC_ABI` overrides it,
  and `load(path)` raises if the library was built with the other ABI. With
  the old 1-byte `BOOL`, a newer DXC writes 4 bytes into the 1-byte `BOOL*`
  out-parameter of `IDxcBlobEncoding::GetEncoding`.

- `tests/test_reader_reference.py` cross-checks winmd2py's reader against the
  `winmd` package (py-winmd) on every type of `Windows.Win32.winmd`; `winmd`
  is a test dependency only.

### Changed

- README: MiniCOM keeps `BOOL` as `long` (forderud/MiniCOM#58 was declined
  because its `#import`-generated headers say `long`), so the `BOOL`
  declaration for MiniCOM libraries stays; `int`/`VARIANT_BOOL` IDL needs none.
- README: link the MiniCOM PRs that give BSTR and SAFEARRAY the Windows layout
  (forderud/MiniCOM#60, forderud/MiniCOM#61), which `LibraryAllocator` and the
  `SafeArray*` exports pick up once they land.

## [0.1.0] - 2026-11-08

Initial release.

- `portacom`: the runtime. Calls classic (IUnknown-based) COM interfaces
  through ctypes on Windows, Linux and macOS, implements them in Python, and
  converts BSTRs, VARIANTs, SAFEARRAYs, GUIDs, enums and callbacks. IDispatch
  automation. A library built for Linux or macOS declares how it differs from
  the Windows ABI with `portacom.use_abi`. Pure Python, no dependencies.
- `winmd2py`: generates portacom bindings from a `.winmd` file, in pure
  Python, including types from other files (`--ref`) and every architecture.
- `portacom-dxc`: DirectX Shader Compiler bindings plus `compile()` and
  `disassemble()`.

[Unreleased]: https://github.com/mkomaiha/portacom/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/mkomaiha/portacom/releases/tag/v0.1.0
