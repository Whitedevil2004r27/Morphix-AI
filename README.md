# Morphix AI

**New Face. Same Motion.**

A Windows research application for authorized, selected-face video replacement. The React Studio runs on loopback with a FastAPI service. It analyzes the source, maps approved portraits to tracks, renders an AI-labelled MP4 and plays synchronized comparisons. The included portraits and sample videos are synthetic.

**Local noncommercial research only.** Model files are excluded. InsightFace pretrained weights restrict use and converted GHOST rights remain unverified. Do not deploy publicly or commercially. Obtain permission for the specific transformation from everyone depicted. Fraud, deceptive impersonation and nonconsensual intimate content are prohibited.

## Start locally

Follow the [Windows setup and model guide](backend/README.md). Use Python 3.11 and Node 24. After installing dependencies and supplying verified models, run these in separate terminals from the checkout.

~~~powershell
Set-Location backend
.\.venv\Scripts\python.exe -m app.main
~~~

~~~powershell
npm.cmd run dev -- --host 127.0.0.1 --port 5174
~~~

Open [Studio](http://127.0.0.1:5174/#studio), choose **Try synthetic sample**, confirm permission, analyze and check the assigned track. Choose Fast, Balanced or High Quality. Generate and review the entire comparison before downloading. Skipped frames retain the original content. High Quality adds optional local restoration with a per-crop identity check.

[Phase 2.5 results](backend/PHASE-2.5.md) cover synthetic tests, settings and known failures. Real conversational validation is pending. Run the frontend build with `npm.cmd run build`. The separate export configuration screen does not transcode additional formats.

## Walkthrough

- Switch portraits on Home or open Watch Transformation. The six scenes use synthetic artwork, modeled depth and synchronized sample clips. Without WebGL the portrait controls use still images.
- Open AI Studio and select Try synthetic sample, or choose local media. Confirm permission only for authorized footage. Set the frame stepping rate to match the source. Frame stepping uses time offsets and may be approximate for variable frame rates.
- Set In and Out at the current playhead. Waveforms use browser audio decoding for clips under 80 MB and 10 minutes. Codec support varies by browser.
- Save draft explicitly to persist media and configuration in IndexedDB. Clearing site data removes local drafts. Unsaved edits are lost if you reload or open a different project.
- Review workflow shows the planned stages and offers an explicit Save to local server action. Use Settings to manage these separate copies. Default media retention is seven days.
- Export Studio saves configuration only. Use Generate Video in Studio for MP4 rendering.

## Source

Home.jsx handles storytelling. Face.jsx and scene.js provide the interactive portrait. Studio.jsx owns the upload, processing and output interfaces. Player.jsx implements media playback and timeline analysis. main.jsx manages routing, projects and preferences. Run `npm run samples` only to rebuild the included MP4 samples from the two synthetic WebP portraits.
