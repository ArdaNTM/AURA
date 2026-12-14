"""Opt-in Qwen FlashAttention2 variable-length batches, scoped to 512 tokens.

Authorization and provenance remain the caller's responsibility. The planner
consumes the caller's fixed row order without shuffle, padding, or truncation.
"""
from dataclasses import dataclass

import dataset_manifest as gate
import verify_collator as reference

PACKED_CONTEXT = 512
BACKEND = "flash_attention_2"
IGNORE = reference.IGNORE


@dataclass(frozen=True)
class Group:
    indices: tuple[int, ...]
    tokens: int


def ordered_groups(lengths, limit):
    """Stable contiguous grouping; never splits, reorders or drops an example."""
    if type(limit) is not int or limit != PACKED_CONTEXT:
        raise gate.ValidationError("Paketli eğitim yalnızca 512 bağlamı destekliyor.")
    groups = []
    indices, used = [], 0
    for index, length in enumerate(lengths):
        if type(length) is not int or not 1 < length <= limit:
            raise gate.ValidationError("Örneğin tamamı paket bağlamına sığmalı.")
        if used + length > limit:
            groups.append(Group(tuple(indices), used))
            indices, used = [], 0
        indices.append(index)
        used += length
    if indices:
        groups.append(Group(tuple(indices), used))
    return groups


def collate_group(torch, rows, *, context, vocab_size, eos_id, backend=BACKEND, pad_id=None):
    """Return model kwargs and separate exact accounting for one physical pack.

    Explicit FA2 cumulative lengths preserve the attention boundary. The first
    label of every original example remains masked across the global causal
    shift. Never pass an attention mask with these kwargs.
    """
    if backend != BACKEND or type(context) is not int or context != PACKED_CONTEXT:
        raise gate.ValidationError("Paketli eğitim 512 bağlamı ve FlashAttention2 gerektiriyor.")
    if not isinstance(rows, (list, tuple)) or not 0 < len(rows) <= context // 2:
        raise gate.ValidationError("Paket boş veya segment sayısı geçersiz.")
    if (type(vocab_size) is not int or not 0 < vocab_size <= 2**31
            or type(eos_id) is not int or not 0 <= eos_id < vocab_size
            or (pad_id is not None
                and (type(pad_id) is not int or not 0 <= pad_id < vocab_size or pad_id == eos_id))):
        raise gate.ValidationError("Paket token sınırları geçersiz.")

    tokens, labels, positions, boundaries = [], [], [], [0]
    for row in rows:
        if not isinstance(row, dict) or set(row) != {"input_ids", "labels"}:
            raise gate.ValidationError("Paket örneğinin alanları geçersiz.")
        xs, ys = row["input_ids"], row["labels"]
        if (not isinstance(xs, (tuple, list)) or not isinstance(ys, (tuple, list))
                or not 1 < len(xs) == len(ys) or boundaries[-1] + len(xs) > context):
            raise gate.ValidationError("Paket örneğinin uzunluğu geçersiz.")
        if any(type(x) is not int or not 0 <= x < vocab_size or x == pad_id
               or type(y) is not int or y not in (IGNORE, x)
               for x, y in zip(xs, ys, strict=True)):
            raise gate.ValidationError("Paket tokenı, PAD veya nedensel etiket geçersiz.")
        if ys[0] != IGNORE or eos_id not in ys[1:]:
            raise gate.ValidationError("Segment başlangıcı maskeli ve hedef EOS mevcut olmalı.")
        tokens.extend(xs)
        labels.extend(ys)
        positions.extend(range(len(xs)))
        boundaries.append(boundaries[-1] + len(xs))

    maximum = max(right - left for left, right in zip(boundaries, boundaries[1:]))
    cumulative = torch.tensor(boundaries, dtype=torch.int32)
    kwargs = {
        "input_ids": torch.tensor([tokens], dtype=torch.long),
        "labels": torch.tensor([labels], dtype=torch.long),
        "position_ids": torch.tensor([positions], dtype=torch.long),
        "cu_seq_lens_q": cumulative,
        "cu_seq_lens_k": cumulative.clone(),
        "max_length_q": maximum,
        "max_length_k": maximum,
        "deterministic": True,
    }
    meta = {
        "non_padding_tokens": len(tokens),
        "supervised_tokens": sum(y != IGNORE for y in labels),
        "segment_boundaries": tuple(boundaries),
        "segment_count": len(rows),
    }
    return kwargs, meta
