# Morphix AI — Owner-Ready Model Licensing Inquiry Package (UNSENT DRAFTS)

> **STATUS: UNSENT — FOR PROJECT OWNER REVIEW ONLY.**
> Under Phase 3.3 Zero-Spend Development Mode, **zero emails, contact forms, or license applications have been transmitted.** The project owner must review, customize sender details, and explicitly decide whether to send any inquiry.

---

## 1. Verified Rightsholder Contact Channels

| Rightsholder | Models Covered | Primary Official Source | Verified Contact Channel |
|---|---|---|---|
| **InsightFace (DeepInsight / InsightFace AI Technology Limited)** | `arcface_w600k_r50.onnx` (WebFace600K ResNet-50) | `https://github.com/deepinsight/insightface` / `https://insightface.ai` | `contact@insightface.ai` (official commercial & hosted-use licensing contact published on `insightface.ai` & repository README) |
| **AI-Forever / Sber AI** | `ghost_1_256.onnx` and `arcface_converter_ghost.onnx` (GHOST 1.0) | `https://github.com/ai-forever/ghost` | Official repository Issues / Maintainer contacts listed at `https://github.com/ai-forever/ghost` (confirm current corporate legal/licensing email via official repo before transmission) |
| **FaceFusion Maintainers (ONNX conversion provenance only)** | ONNX conversion provenance for `models-3.0.0` | `https://huggingface.co/facefusion/models-3.0.0` | Confirm upstream conversion script / verify direct conversion from official AI-Forever PyTorch checkpoints instead of relying on third-party mirrors |

---

## 2. Draft Inquiry A — InsightFace (`contact@insightface.ai`)

**Subject:** Licensing Inquiry — Free, Non-Monetized Open-Source Platform (`Morphix AI`) Using `w600k_r50` ArcFace Weights

Dear InsightFace Licensing Team,

I am the maintainer of **Morphix AI**, a 100% free, login-free, open-source (Apache-2.0 source code) AI video studio designed around explicit user consent, revocable processing grants, and mandatory visible & metadata AI-content disclosure on every generated frame.

During our local research preview, we evaluated the `w600k_r50` ResNet-50 ArcFace identity encoder (`arcface_w600k_r50.onnx`, SHA-256 `f1f79dc3b0b79a69f94799af1fffebff09fbd78fd96a275fd8f0cbbea23270d1`). Because your repository explicitly limits pretrained weights to non-commercial research, we have **disabled public AI processing by default** via a fail-closed release gate and do not redistribute any InsightFace weights.

Before considering any free public deployment, could you please clarify your licensing terms and available options for the following exact scenario?

1. **Free Public Hosted Inference:** Does operating a completely free, non-monetized (zero subscriptions, zero ads, zero paid tiers, zero user data sales) public web service require a commercial InsightFace license, or is a free/non-commercial public-service license available?
2. **ONNX Conversion & Execution:** If licensed, are we permitted to run the official weights in ONNX format on server-side GPUs (DirectML/CUDA) for server-side inference only?
3. **Self-Hosting Separation:** If our Apache-2.0 source code remains separate from model weights (never redistributing InsightFace weights in Git or Docker images), what obligations apply to end users who self-host Morphix AI privately?
4. **Pricing & Restrictions:** If a paid license is required for free public hosted inference, what is the fee structure (annual / perpetual / per-instance), attribution requirement, and acceptable-use compliance requirement?
5. **Training-Data Indemnification / Constraints:** Are there specific WebFace600K downstream restrictions we must honor even under a paid InsightFace license?

Thank you for your time and for your research contributions.

Best regards,
`[PROJECT OWNER NAME]`
`[CONTACT EMAIL]`
Morphix AI

---

## 3. Draft Inquiry B — AI-Forever / Sber AI (GHOST 1.0 Maintainers)

**Subject:** Weight Licensing & Provenance Clarification — GHOST 1.0 (`ghost_1_256` & Identity Converter) for Free Open-Source Platform (`Morphix AI`)

Dear AI-Forever / GHOST Maintainers,

I maintain **Morphix AI**, a free, login-free, open-source (Apache-2.0 source code) consent-gated AI video studio with mandatory visible AI-generated disclosure on every frame.

We currently keep all public AI processing disabled pending formal verification of pretrained model weight rights. While `https://github.com/ai-forever/ghost` carries an Apache-2.0 license for its source code, we want to confirm the exact legal status of the **pretrained GHOST 1.0 generator and identity converter weights** before making any deployment decision:

1. **Pretrained Weight License:** Are the official GHOST 1.0 pretrained checkpoints licensed under Apache-2.0 for **free public hosted inference**, or are they restricted to non-commercial/academic research due to training datasets (VGGFace2, CelebA-HQ) or InsightFace ArcFace teacher dependencies?
2. **Official ONNX Conversion Rights:** If hosted use is permitted, may we convert the official upstream PyTorch checkpoints directly to ONNX ourselves rather than relying on third-party mirrors (e.g., `facefusion/models-3.0.0`), and verify official checksums?
3. **Model Redistribution vs. Hosted-Only Use:** Is redistribution of converted ONNX weights prohibited, and if we never redistribute weights (hosted server-side inference only), what attribution and license notices are required?
4. **Coupling to ArcFace:** Does running GHOST 1.0 with an independently licensed InsightFace ArcFace license satisfy all upstream AI-Forever requirements, or are additional dataset/weight permissions required?

Thank you for your guidance and your open research.

Best regards,
`[PROJECT OWNER NAME]`
`[CONTACT EMAIL]`
Morphix AI

---

## 4. Unresolved Legal Questions Requiring Qualified Counsel / Rightsholder Confirmation

1. **"Free Public Service" vs. "Non-Commercial Research":** Operating a public web application open to the general public—even with zero revenue, zero ads, and zero paywalls—is frequently treated as *operational public service deployment* rather than *academic/non-commercial research*. Do not assume "free" equals "non-commercial research."
2. **Upstream Dataset Restrictions (WebFace600K, VGGFace2, CelebA-HQ):** Even if a model author grants permission for model weights, third-party dataset terms (e.g., VGGFace2 academic-only terms) can independently cloud public-service eligibility unless the rightsholder warrants clean training-data clearance or trains on an explicitly cleared dataset.
3. **Third-Party ONNX Mirror Provenance (`facefusion/models-3.0.0`):** Even after obtaining upstream permission, Morphix AI should convert directly from official rightsholder checkpoints (or obtain official rightsholder-signed ONNX checksums) rather than trusting unverified community conversions.
4. **Biometric Privacy & Synthetic Media Regulations:** Public operation must additionally comply with applicable regional laws governing biometric data processing and synthetic media disclosure (e.g., EU AI Act transparency obligations, US state likeness/deepfake laws, GDPR/BIPA considerations for server-side facial vectors).
