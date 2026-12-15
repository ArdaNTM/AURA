# Kaggle T4 acceptance: public-input benchmark only

**Evidence scope:** Real CUDA weight updates on pinned `Qwen/Qwen3-4B-Instruct-2507` (`cdbee75f17c01a7cc42f958dc650907174af0554`), using generated benchmark inputs only. These were measured in prior accelerator runs; this documentation-only PR does not rerun them. No internal AURA corpus, held-out tests, V1 artifact or private checkpoints are included. No model quality, production readiness, paid tier or Oracle claim.

## Reported runs

| Run | Reported observation |
| --- | --- |
| Initial one-GPU canary | Tesla T4, 8 committed optimizer updates, 280 input tokens/s, median 1.28 s/update, peak reserved 5.15 GiB, minimum available host RAM 26.5 GiB. |
| Initial two-GPU canary | Tesla T4 ×2, 8 committed optimizer updates, 420 input tokens/s, median 0.86 s/update, peak reserved 5.15/5.12 GiB, minimum available host RAM 25.1 GiB. Restored committed step 4 into new processes within the same Kaggle session; reached step 8. |
| Bounded configuration sweep | 8 profiles, 24 actual committed optimizer updates. Best measured profile: Tesla T4 ×2, per-device microbatch 2, 724 input tokens/s, 7.90 s/update, reported peak VRAM utilization 72.8%. This is a separate workload from the initial canary; do not report 724↔420 as a controlled speedup. |
| Independent session recovery | New Kaggle session resumed step 3 from a pinned, independently SHA-checked source checkpoint and committed a real optimizer update/checkpoint at step 4. 7.57 s for that single step, 756 input tokens/s, zero swap. Do not treat this one update as steady-state throughput. |

Kaggle runtime: Python 3.13.16, PyTorch 2.11.0+cu130, Transformers 5.20.2, Accelerate 1.15.0, PEFT 0.21.2, Datasets 4.8.5, Safetensors 0.8.0, Tokenizers 0.23.3, huggingface-hub 1.33.0 and bitsandbytes 0.51.0. Two Tesla T4s hold 15 GiB-class VRAM each, not one pooled 30 GiB device. Use per-device VRAM records, not an aggregated estimate. The published bitsandbytes wheel pin covers the documented Linux x86_64 Turing/CUDA 13 backend; the native runtime still requires a real live-device probe. The public Kaggle registry mount named “4b” did not match the pinned weights/tokenizer and was rejected; only verified upstream file bytes were used. No checkpoints, raw notebook output or private run links appear in this repository artifact.

## Acceptance boundaries

- **Resume is not a deterministic-equivalence claim.** It proves verified restore plus a subsequent measured update and a committed checkpoint. A separate uninterrupted control matched across seed, assignments, dependency set, hardware/driver, checkpoint cut and deterministic ops would be needed for bit-identical adapter/optimizer claims.
- Finite loss, a changed LoRA tensor, exact checkpoint SHA and committed receipt establish a real step. No claim follows about improved answers, mean downstream score, full-corpus coverage or readiness for Ollama. FP16 overflow, CUDA OOM, forced stop and aborted notebook versions are not successful updates unless a complete and verified receipt exists.
- Report input non-padding tokens/s and supervised tokens/s separately. Capture elapsed wall time and exact metric window (warm-up excludes first updates); CUDA reserved/allocated/driver usage and sampled GPU utilization are different quantities. A standalone NCCL timing if present is **not** per-step exposed DDP communication time.
- For comparisons use actual same rows, same global batch and loss normalization, same cache/mode, attention masks, no cross-example attention, same context and supervised-token count, and fresh untouched output locations. Keep original Model Factory CUDA and V4 CPU paths unchanged.
- This documentation-only change does not add a trainer, modify the CPU or CUDA backends, or include datasets, prompts, model artifacts, raw logs or private run links.

## Reproduction status

The independent session recovery and sweep results are recorded from the existing accepted run evidence. This PR adds documentation only. It does not claim a new training run, executable integration, or deployment.
