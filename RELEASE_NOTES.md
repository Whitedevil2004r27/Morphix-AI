# Morphix AI v1.0.0 Local Research Preview

**New Face. Same Motion.**

This proposed release is for authorized, local noncommercial research on one trusted Windows PC. It includes no model weights, installer, cloud service or public endpoint. See the [setup guide](README.md) and [measured release checks](backend/PHASE-2.8.md).

## What is available

The Studio supports source and portrait validation, explicit track assignment, timeline trim, three quality presets, labelled MP4 generation, original and generated comparisons, private export history, cancellation, retry, downloads and deletion. Generation and export each require approval. Keep the same browser profile, hostname and port. The Windows launcher checks installed prerequisites and starts one local worker. Settings reports local system state and can export a limited diagnostic summary.

## Upgrading from Phase 2.7

Stop old API and frontend instances. Keep the existing trusted browser profile and its workspace credential. Take a [private metadata backup](backend/README.md) and separately protect the corresponding media. Start with the same private storage directory. Schema changes are additive. Interrupted processing requires resubmission. A changed project grant can require fresh validation and generation. Backups and downloads have separate retention.

## Experimental and unsupported uses

- Identity retention, restoration, expression transfer, occlusion handling and temporal consistency are experimental. Uncertain tracks can be left unchanged. Inspect the full result, including skipped frames.
- Validation uses synthetic adult fixtures. Natural conversation, speech and blinking, extreme rotation, transparent glasses, skin-colored hands, long occlusion, complicated face overlap and varying real lighting remain unverified. The private authorized-adult directory is reserved for future approved testing.
- Resolution selection controls delivery scaling. Upscaling cannot prove equivalent source processing or add original detail. No sustained speed, real-time playback during generation, arbitrary duration, 4K processing, CUDA acceleration or alternate export format is promised.
- Consent is self-attested. The software cannot independently verify legal authority. Visible AI disclosure and metadata are mandatory. Other programs can remove metadata or edit pixels.
- No public or commercial deployment. InsightFace weights are restricted to noncommercial research. Commercial rights and redistribution permissions for converted GHOST weights remain unresolved. Read [model terms](MODEL_LICENSES.md), [security](SECURITY.md) and [privacy](PRIVACY.md). A fresh advisory audit, independent abuse safeguards and an appropriate authentication and storage design remain prerequisites for any broader review.
