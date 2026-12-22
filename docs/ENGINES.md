---
permalink: engines
layout: default
title: "Engine SDKs: Unity and Unreal"
description: "Consume the Mycelium C ABI v2 from Unity (C#) and Unreal (C++)."
---

# Engine SDKs: Unity and Unreal

The C ABI (`capi/`, header `capi/include/myc.h`) is the engine-neutral read
door: open a data root, read a snapshot's manifest, run an exact top-k search,
and verify every row. The write door (`myc_tick`, `myc_put_many`) answers
`MYC_E_UNSUPPORTED` by design - the authoritative writer is the Python store
(`mycelium.world.World`), and an engine client reads.

Build the library once per platform:

```bash
cargo build --release --manifest-path capi/Cargo.toml
# Linux:   capi/target/release/libmycelium_capi.so
# macOS:   capi/target/release/libmycelium_capi.dylib
# Windows: capi/target/release/mycelium_capi.dll
```

`capi/tests/abi_smoke.py` is the ctypes proof that the build answers
`stats`, `search`, `verify` and refuses the write door.

## Unity (C#, P/Invoke)

Copy the library into `Assets/Plugins/<platform>/` so Unity ships it with the
player, and declare the surface once:

```csharp
using System;
using System.Runtime.InteropServices;

public static class Mycelium
{
    private const string Lib = "mycelium_capi";

    [DllImport(Lib)] public static extern IntPtr myc_open(string root);
    [DllImport(Lib)] public static extern void myc_close(IntPtr db);
    [DllImport(Lib)] public static extern int myc_stats(IntPtr db, string name, out IntPtr json);
    [DllImport(Lib)]
    public static extern int myc_search(
        IntPtr db, string name, double[] query, UIntPtr dim, UIntPtr k,
        string whereJson, out IntPtr json);
    [DllImport(Lib)] public static extern int myc_verify(IntPtr db, string name, out IntPtr json);
    [DllImport(Lib)] public static extern void myc_free(IntPtr text);
    [DllImport(Lib)] public static extern IntPtr myc_last_error();

    public static string Take(IntPtr json)
    {
        if (json == IntPtr.Zero) return null;
        var text = Marshal.PtrToStringUTF8(json);
        myc_free(json);
        return text;
    }

    public static string Stats(IntPtr db, string snapshot)
    {
        if (myc_stats(db, snapshot, out var json) != 0)
            throw new InvalidOperationException(Marshal.PtrToStringUTF8(myc_last_error()));
        return Take(json);
    }
}
```

Rules that matter on Unity:

- **`out IntPtr`, not `out string`.** The library allocates the JSON; copy it
  with `Marshal.PtrToStringUTF8` and release it with `myc_free`. Letting the
  marshaller own the buffer is the classic leak/overrun.
- **`IntPtr` for the handle.** `myc_open` returns null on failure; the reason is
  in `myc_last_error()`, which is thread-local.
- **IL2CPP needs the library in `Assets/Plugins`** for each target (Linux,
  Windows, macOS, Android, iOS), and the name must match the DllImport
  (`mycelium_capi`).
- **The root is a directory, the snapshot is a name.** `myc_open(root)` then
  `myc_stats(db, "world.mycs")`; absolute snapshot paths are refused.

## Unreal (C++)

Put the header and library under `ThirdParty/Mycelium/` (`include/myc.h`,
`lib/<platform>/`), then declare them in the module's `Build.cs`:

```csharp
private string MyceliumRoot =>
    Path.Combine(ModuleDirectory, "../../ThirdParty/Mycelium");

PublicSystemIncludePaths.Add(Path.Combine(MyceliumRoot, "include"));

if (Target.Platform == UnrealTargetPlatform.Linux)
    PublicAdditionalLibraries.Add(Path.Combine(MyceliumRoot, "lib/Linux/libmycelium_capi.so"));
else if (Target.Platform == UnrealTargetPlatform.Win64)
    PublicAdditionalLibraries.Add(Path.Combine(MyceliumRoot, "lib/Win64/mycelium_capi.lib"));

PublicDefinitions.Add("MYCELIUM_CAPI=1");
```

Wrap the include and use the surface:

```cpp
THIRD_PARTY_INCLUDES_START
#include "myc.h"
THIRD_PARTY_INCLUDES_END

void UMyceliumSubsystem::Open(const FString& Root)
{
    Handle = myc_open(TCHAR_TO_UTF8(*Root));
    if (Handle == nullptr)
    {
        UE_LOG(LogTemp, Error, TEXT("myc_open: %hs"), myc_last_error());
    }
}

FString UMyceliumSubsystem::Stats(const FString& Snapshot) const
{
    char* Json = nullptr;
    if (myc_stats(Handle, TCHAR_TO_UTF8(*Snapshot), &Json) != MYC_OK)
    {
        return FString(UTF8_TO_TCHAR(myc_last_error()));
    }
    FString Text(UTF8_TO_TCHAR(Json));
    myc_free(Json);
    return Text;
}
```

Rules that matter on Unreal:

- **UTF-8 at the boundary.** `TCHAR_TO_UTF8` on the way in, `UTF8_TO_TCHAR` on
  the way out; `FString` is UTF-16 and the ABI is UTF-8.
- **Ship the library.** `PublicAdditionalLibraries` links it for the editor and
  the game module; add the `.so`/`.dll` to `RuntimeDependencies` (or the
  packaged build) so the loader finds it.
- **Free what the library allocates** with `myc_free`, never `delete`.
- **Read the status code, not just the JSON.** `MYC_E_UNSUPPORTED` from
  `myc_tick`/`myc_put_many` is the boundary working as intended, not a bug.

## What both engines get

| Call | Answers |
| --- | --- |
| `myc_open(root)` | a handle, or null with `myc_last_error()` |
| `myc_stats(db, name, &json)` | the snapshot manifest summary |
| `myc_search(db, name, query, dim, k, where, &json)` | exact squared-L2 top-k |
| `myc_verify(db, name, &json)` | decode every row; checksum failures surface here |
| `myc_tick`, `myc_put_many` | `MYC_E_UNSUPPORTED` (the write door is Python) |

Godot has its own path: it reads `MYCS4` packs directly over HTTP byte ranges
(`examples/godot/`), which needs no shared library at all.
