"""Weight-file facts for the Needle depth benchmark.

Reads `.cact` headers and can ladder-slice a production archive while keeping
its CQ bit widths. Does not load Needle and does not call RIMAPI.
"""

from __future__ import annotations

import hashlib
import shutil
import site
import struct
import subprocess
import sys
from pathlib import Path
from typing import Any

_TAG = 0x05E12A84
_HDR_FMT = "<48If"
_REC_FMT = "<BBHIIIIQQII"
_REC_SIZE = struct.calcsize(_REC_FMT)
_HDR_SIZE = struct.calcsize(_HDR_FMT)
_ALIGN = 64
_FP16, _FP32, _CQ, _RAW = 1, 2, 3, 4
_TERNARY_RECORD_BITS = 5


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_cact(path: Path) -> dict[str, Any]:
    """Layer count and CQ bit widths from the archive header. Does not unpack weights."""
    with path.open("rb") as handle:
        raw_header = handle.read(_HDR_SIZE)
        if len(raw_header) != _HDR_SIZE:
            raise ValueError(f"{path} is too small to be a Needle 3 .cact archive")
        header = struct.unpack(_HDR_FMT, raw_header)
        if header[0] != _TAG:
            raise ValueError(f"{path} is not a Needle 3 .cact archive")
        tensor_count = int(header[1])
        codebook_bytes = int(header[2]) * 4
        handle.seek(_HDR_SIZE + codebook_bytes)
        counts: dict[int, int] = {}
        for _ in range(tensor_count):
            record = handle.read(_REC_SIZE)
            if len(record) != _REC_SIZE:
                raise ValueError(f"{path} tensor directory is truncated")
            fields = struct.unpack(_REC_FMT, record)
            if fields[0] != _CQ:
                continue
            bits = int(fields[10])
            counts[bits] = counts.get(bits, 0) + 1
    return {
        "path": str(path),
        "size": path.stat().st_size,
        "layers": int(header[10]),
        "kv_bits": int(header[4]),
        "cq_bit_counts": {str(bits): count for bits, count in sorted(counts.items())},
        "cq_bits": sorted(counts),
    }


def quantization_matches(reference: dict[str, Any], candidate: dict[str, Any]) -> bool:
    """Same CQ bit-width set. A 4-bit-only export does not match the published archive."""
    return list(reference.get("cq_bits") or []) == list(candidate.get("cq_bits") or [])


def needle_executable() -> Path | None:
    found = shutil.which("needle")
    if found:
        return Path(found)
    scripts = Path(site.getusersitepackages()).resolve().parent / "Scripts" / "needle.exe"
    beside = Path(sys.executable).resolve().parent / "Scripts" / "needle.exe"
    for candidate in (scripts, beside):
        if candidate.is_file():
            return candidate
    return None


def command_help(executable: Path, command: str) -> str:
    completed = subprocess.run(
        [str(executable), command, "--help"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return ((completed.stdout or "") + (completed.stderr or "")).strip()


def bits_flag_available(help_text: str) -> bool:
    return "--bits" in help_text


def layers_flag_available(help_text: str) -> bool:
    return "--layers" in help_text


def layer_build_argv(
    executable: Path,
    checkpoint: Path,
    layers: int,
    out: Path,
    help_text: str,
) -> list[str] | None:
    """Argv using only flags present in `needle build --help`. None when 2-bit cannot be requested."""
    if not layers_flag_available(help_text) or not bits_flag_available(help_text) or "--out" not in help_text:
        return None
    return [
        str(executable),
        "build",
        str(checkpoint),
        "--layers",
        str(layers),
        "--bits",
        "2",
        "--out",
        str(out),
    ]


def ladder_layer_indices(num_layers: int, depth: int) -> tuple[int, ...]:
    """Stable nested rung indices used by Needle 3 ladder exports."""
    if not 2 <= depth <= num_layers:
        raise ValueError(f"ladder depth must be in [2, {num_layers}], got {depth}")
    order = _ladder_layer_order(num_layers)
    return tuple(sorted(order[:depth]))


def slice_cact_to_depth(source: Path, destination: Path, depth: int) -> dict[str, Any]:
    """Write a depth rung of `source` while copying CQ packed blobs unchanged.

    Local `needle build --layers N` re-quantises to 4-bit. Production Needle 3
    archives use mixed CQ widths (mostly 2-bit). This keeps those widths.
    """
    raw = source.read_bytes()
    header = struct.unpack_from(_HDR_FMT, raw, 0)
    if header[0] != _TAG:
        raise ValueError(f"{source} is not a Needle 3 .cact archive")
    codebook_len = int(header[2])
    num_layers = int(header[10])
    qkv_taps = int(header[19])
    num_sites = int(header[31])
    engram_sites = tuple(header[32 : 32 + num_sites])
    if depth == num_layers:
        destination.write_bytes(raw)
        return {
            "path": str(destination),
            "layers": depth,
            "source_layers": num_layers,
            "build_command": f"copy {source}",
            "selected_layers": list(range(num_layers)),
        }
    selected = ladder_layer_indices(num_layers, depth)
    remap = {old: index for index, old in enumerate(selected)}
    selected_set = set(selected)
    tensors = _read_directory(raw, header)
    per_layer = _tensors_per_layer(qkv_taps)
    expected_layers_end = 1 + per_layer * num_layers
    if len(tensors) < expected_layers_end + 11:
        raise ValueError(f"{source} tensor layout is shorter than a full {num_layers}-layer archive")
    out: list[dict[str, Any]] = [dict(tensors[0])]
    for old_layer in selected:
        start = 1 + old_layer * per_layer
        out.extend(dict(item) for item in tensors[start : start + per_layer])
    cursor = expected_layers_end
    mhc_fp16 = tensors[cursor : cursor + 6]
    mhc_phi = tensors[cursor + 6 : cursor + 9]
    hada = tensors[cursor + 9 : cursor + 11]
    cursor += 11
    if len(mhc_fp16) != 6 or len(mhc_phi) != 3 or len(hada) != 2:
        raise ValueError(f"{source} MHC/hada block is incomplete")
    for item in mhc_fp16:
        out.append(_slice_fp16_leading_axis(item, selected))
    for item in mhc_phi:
        out.append(_slice_cq_layer_blocks(item, num_layers, selected))
    out.extend(dict(item) for item in hada)
    engram_keep = [layer for layer in engram_sites if layer in selected_set]
    for site_index, layer in enumerate(engram_sites):
        block = tensors[cursor + site_index * 4 : cursor + site_index * 4 + 4]
        if len(block) != 4:
            raise ValueError(f"{source} engram site {site_index} is incomplete")
        if layer in selected_set:
            out.extend(dict(item) for item in block)
    cursor += num_sites * 4
    if cursor >= len(tensors) or tensors[cursor]["dtype"] != _FP16:
        raise ValueError(f"{source} final_norm is missing")
    out.append(dict(tensors[cursor]))
    cursor += 1
    head_rows = (0, *(layer + 1 for layer in selected))
    out.extend(_slice_heads(tensors[cursor:], head_rows, depth))
    new_sites = tuple(remap[layer] for layer in engram_keep)
    gmask_old = int(header[17]) | (int(header[18]) << 32)
    old_globals = tuple(index for index in range(num_layers) if (gmask_old >> index) & 1)
    new_globals = tuple(remap[index] for index in old_globals if index in remap)
    gmask = 0
    for index in new_globals:
        gmask |= 1 << index
    sites16 = list(new_sites) + [0] * 16
    codebook = raw[_HDR_SIZE : _HDR_SIZE + codebook_len * 4]
    body = _pack_archive(
        header=header,
        codebook=codebook,
        tensors=out,
        num_layers=depth,
        gmask=gmask,
        num_sites=len(new_sites),
        sites16=sites16[:16],
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(body)
    return {
        "path": str(destination),
        "layers": depth,
        "source_layers": num_layers,
        "selected_layers": list(selected),
        "engram_layers": list(new_sites),
        "global_layers": list(new_globals),
        "build_command": (
            f"ladder-slice {source} --layers {depth} --out {destination} "
            "(preserve production CQ bit widths; needle build lacks --bits)"
        ),
        "size": len(body),
    }


def _ladder_layer_order(num_layers: int) -> tuple[int, ...]:
    if num_layers < 1:
        raise ValueError("models require at least one layer")
    if num_layers == 1:
        return (0,)
    selected = [0, num_layers - 1]
    order = list(selected)
    while len(order) < num_layers:
        selected.sort()
        _gap, left, right = max(
            (
                (right - left, left, right)
                for left, right in zip(selected, selected[1:], strict=False)
                if right - left > 1
            ),
            key=lambda item: (item[0], -item[1]),
        )
        candidate = (left + right) // 2
        selected.append(candidate)
        order.append(candidate)
    return tuple(order)


def _tensors_per_layer(qkv_taps: int) -> int:
    # norm_in, q/k/v, optional taps, q/k norm, gate/out, post/attn/pre,
    # d1..d4/b2, w1a..w3b, cond_v/u
    return 1 + 3 + (3 if qkv_taps else 0) + 2 + 2 + 1 + 1 + 1 + 5 + 6 + 2


def _read_directory(raw: bytes, header: tuple[Any, ...]) -> list[dict[str, Any]]:
    codebook_bytes = int(header[2]) * 4
    offset = _HDR_SIZE + codebook_bytes
    rows: list[dict[str, Any]] = []
    for _ in range(int(header[1])):
        fields = struct.unpack_from(_REC_FMT, raw, offset)
        offset += _REC_SIZE
        dtype, ndim = int(fields[0]), int(fields[1])
        shape = tuple(int(item) for item in fields[3 : 3 + ndim])
        blob_off, nbytes, group, bits = int(fields[7]), int(fields[8]), int(fields[9]), int(fields[10])
        rows.append(
            {
                "dtype": dtype,
                "ndim": ndim,
                "shape": shape,
                "group": group,
                "bits": bits,
                "blob": raw[blob_off : blob_off + nbytes],
            }
        )
    return rows


def _align(value: int) -> int:
    return (value + _ALIGN - 1) & ~(_ALIGN - 1)


def _pack_archive(
    *,
    header: tuple[Any, ...],
    codebook: bytes,
    tensors: list[dict[str, Any]],
    num_layers: int,
    gmask: int,
    num_sites: int,
    sites16: list[int],
) -> bytes:
    fields = list(header)
    fields[1] = len(tensors)
    fields[10] = num_layers
    fields[17] = gmask & 0xFFFFFFFF
    fields[18] = (gmask >> 32) & 0xFFFFFFFF
    fields[31] = num_sites
    for index, layer in enumerate(sites16):
        fields[32 + index] = layer
    prefix = struct.pack(_HDR_FMT, *fields) + codebook
    position = len(prefix) + len(tensors) * _REC_SIZE
    offsets: list[int] = []
    for item in tensors:
        position = _align(position)
        offsets.append(position)
        position += len(item["blob"])
    directory = b"".join(
        struct.pack(
            _REC_FMT,
            int(item["dtype"]),
            len(item["shape"]),
            0,
            *(list(item["shape"]) + [0, 0, 0, 0])[:4],
            offsets[index],
            len(item["blob"]),
            int(item["group"]),
            int(item["bits"]),
        )
        for index, item in enumerate(tensors)
    )
    buf = bytearray(prefix + directory)
    for index, item in enumerate(tensors):
        buf.extend(b"\x00" * (offsets[index] - len(buf)))
        buf.extend(item["blob"])
    return bytes(buf)


def _slice_fp16_leading_axis(item: dict[str, Any], selected: tuple[int, ...]) -> dict[str, Any]:
    if item["dtype"] != _FP16:
        raise ValueError("expected FP16 MHC tensor")
    shape = item["shape"]
    if not shape:
        raise ValueError("MHC FP16 tensor has empty shape")
    row = 2
    for dim in shape[1:]:
        row *= int(dim)
    blob = item["blob"]
    if len(blob) != int(shape[0]) * row:
        raise ValueError("MHC FP16 blob size does not match shape")
    pieces = [blob[index * row : (index + 1) * row] for index in selected]
    new_shape = (len(selected), *shape[1:])
    return {
        "dtype": _FP16,
        "ndim": len(new_shape),
        "shape": new_shape,
        "group": 0,
        "bits": 0,
        "blob": b"".join(pieces),
    }


def _packed_row_bytes(in_pad: int, bits: int) -> int:
    if bits == _TERNARY_RECORD_BITS:
        return in_pad // 4
    return in_pad * bits // 8


def _slice_cq_rows(
    item: dict[str, Any],
    row_indices: tuple[int, ...] | list[int],
) -> dict[str, Any]:
    if item["dtype"] != _CQ:
        raise ValueError("expected CQ tensor")
    shape = item["shape"]
    if len(shape) != 2:
        raise ValueError(f"CQ tensor shape must be rank-2, got {shape}")
    out_dim, in_dim = int(shape[0]), int(shape[1])
    group = int(item["group"])
    bits = int(item["bits"])
    in_pad = (in_dim + group - 1) // group * group
    row_bytes = _packed_row_bytes(in_pad, bits)
    n_packed = out_dim * row_bytes
    blob = item["blob"]
    packed = blob[:n_packed]
    norms = blob[n_packed:]
    norm_cols = in_pad // group
    norm_row = norm_cols * 2
    if len(norms) != out_dim * norm_row:
        raise ValueError("CQ norm section size does not match shape")
    new_packed = b"".join(packed[index * row_bytes : (index + 1) * row_bytes] for index in row_indices)
    new_norms = b"".join(norms[index * norm_row : (index + 1) * norm_row] for index in row_indices)
    return {
        "dtype": _CQ,
        "ndim": 2,
        "shape": (len(row_indices), in_dim),
        "group": group,
        "bits": bits,
        "blob": new_packed + new_norms,
    }


def _slice_cq_layer_blocks(
    item: dict[str, Any],
    num_layers: int,
    selected: tuple[int, ...],
) -> dict[str, Any]:
    shape = item["shape"]
    if len(shape) != 2 or int(shape[0]) % num_layers != 0:
        raise ValueError(f"MHC phi shape {shape} does not match layers={num_layers}")
    block = int(shape[0]) // num_layers
    rows: list[int] = []
    for layer in selected:
        start = layer * block
        rows.extend(range(start, start + block))
    return _slice_cq_rows(item, rows)


def _slice_heads(
    tensors: list[dict[str, Any]],
    head_rows: tuple[int, ...],
    depth: int,
) -> list[dict[str, Any]]:
    if not tensors:
        return []
    if tensors[-1]["dtype"] != _RAW:
        raise ValueError("tokenizer RAW tensor missing at archive end")
    if tensors[0]["dtype"] != _FP16 or tensors[0]["shape"] != (1,):
        # No probe heads: only tokenizer remains.
        if len(tensors) == 1:
            return [dict(tensors[0])]
        raise ValueError("unexpected head block before tokenizer")
    out: list[dict[str, Any]] = [dict(tensors[0])]  # manifest
    cursor = 1
    # One confidence head in the production archive: probes, gain, query, row_bias, proj, bias.
    probes = tensors[cursor]
    if probes["dtype"] != _CQ or len(probes["shape"]) != 2:
        raise ValueError("heads.probes missing")
    source_rows = int(probes["shape"][0])
    gain = tensors[cursor + 1]
    if gain["dtype"] != _FP16 or len(gain["shape"]) != 2:
        raise ValueError("heads.gain missing")
    source_l_plus = int(gain["shape"][0])
    k = int(gain["shape"][1])
    if source_rows != source_l_plus * k:
        raise ValueError("heads.probes rows do not match gain")
    if len(head_rows) != depth + 1:
        raise ValueError(f"head row count {len(head_rows)} does not match depth {depth}")
    probe_rows: list[int] = []
    for logical in head_rows:
        start = logical * k
        probe_rows.extend(range(start, start + k))
    out.append(_slice_cq_rows(probes, probe_rows))
    out.append(_slice_fp16_leading_axis(gain, head_rows))
    cursor += 2
    query = tensors[cursor]
    out.append(dict(query))
    cursor += 1
    row_bias = tensors[cursor]
    if row_bias["dtype"] != _FP16 or len(row_bias["shape"]) != 3:
        raise ValueError("heads.row_bias missing")
    # shape (q, L+1, k) — slice axis 1
    q_dim, l_plus, k_dim = row_bias["shape"]
    if int(l_plus) != source_l_plus or int(k_dim) != k:
        raise ValueError("heads.row_bias shape mismatch")
    row = int(k_dim) * 2
    plane = int(l_plus) * row
    blob = row_bias["blob"]
    planes = []
    for q_index in range(int(q_dim)):
        base = q_index * plane
        pieces = [blob[base + index * row : base + (index + 1) * row] for index in head_rows]
        planes.append(b"".join(pieces))
    out.append(
        {
            "dtype": _FP16,
            "ndim": 3,
            "shape": (int(q_dim), len(head_rows), int(k_dim)),
            "group": 0,
            "bits": 0,
            "blob": b"".join(planes),
        }
    )
    cursor += 1
    out.append(dict(tensors[cursor]))  # proj
    cursor += 1
    out.append(dict(tensors[cursor]))  # bias
    cursor += 1
    out.append(dict(tensors[cursor]))  # tokenizer
    if cursor + 1 != len(tensors):
        raise ValueError("unexpected trailing tensors after confidence head")
    return out
