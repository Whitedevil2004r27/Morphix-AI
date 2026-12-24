import React, { useState, useEffect, useRef } from "react";
import {
  ArrowDown,
  ArrowUpRight,
  Play,
  Pause,
  ScanFace,
  UserRound,
  Sparkles,
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  ChevronsLeftRight,
} from "lucide-react";
import Face from "./Face";
export function Launch() {
  return (
    <a href="#studio" className="btn primary">
      Launch AI Studio <ArrowUpRight />
    </a>
  );
}
const titles = [
  "The original performance",
  "Introduce a new identity",
  "Understand every movement",
  "Intelligent transformation",
  "Seamless integration",
  "The final result",
];
const detail = [
  "Start with a video you have permission to edit. Watch the angle of the head change as the subject moves.",
  "Assign a clear, evenly lit portrait to the performer. This synthetic portrait provides the new identity.",
  "Move your pointer over the mesh to explore how landmarks follow the shape of the face.",
  "Scroll to blend the two identities. The motion follows the same path as the original performance.",
  "Compare the warm highlights and violet shadows across the two faces. Drag the divider to inspect the edges.",
  "Slide between the original and the new identity while the motion continues.",
];
function Sample({ paused, split }) {
  const first = useRef(),
    second = useRef();
  useEffect(() => {
    const original = first.current,
      result = second.current;
    const observer = new IntersectionObserver(([entry]) => {
      for (const video of [original, result]) {
        if (
          !entry.isIntersecting ||
          paused ||
          matchMedia("(prefers-reduced-motion: reduce)").matches ||
          document.body.classList.contains("reduced")
        )
          video.pause();
        else video.play().catch(() => {});
      }
    });
    observer.observe(original);
    return () => observer.disconnect();
  }, [paused]);
  return (
    <div className="face">
      <video
        muted
        loop
        playsInline
        preload="none"
        ref={second}
        poster="/result.webp"
        src="/result.mp4"
      />
      <video
        muted
        loop
        playsInline
        preload="none"
        ref={first}
        poster="/original.webp"
        src="/original.mp4"
        style={{ clipPath: "inset(0 " + (100 - split) + "% 0 0)" }}
        onTimeUpdate={() => {
          const a = first.current,
            b = second.current;
          if (a && b && Math.abs(a.currentTime - b.currentTime) > 0.065)
            b.currentTime = a.currentTime;
        }}
      />
    </div>
  );
}
export function Story({ demo = false }) {
  const ref = useRef(),
    [progress, set] = useState(0),
    [paused, pause] = useState(false),
    [split, slide] = useState(50);
  useEffect(() => {
    if (demo) {
      if (paused) return;
      let id = setInterval(() => set((p) => Math.min(5.99, p + 0.01)), 40);
      return () => clearInterval(id);
    }
    const read = () => {
      if (!ref.current) return;
      const range = Math.max(1, ref.current.offsetHeight - innerHeight);
      set(
        Math.max(
          0,
          Math.min(5.99, (-ref.current.getBoundingClientRect().top / range) * 6),
        ),
      );
    };
    read();
    window.addEventListener("scroll", read);
    return () => window.removeEventListener("scroll", read);
  }, [demo, paused]);
  let i = Math.floor(progress),
    f = progress - i;
  function go(n) {
    if (demo) {
      set(n);
    } else
      window.scrollTo(
        0,
        scrollY +
          ref.current.getBoundingClientRect().top +
          ((ref.current.offsetHeight - innerHeight) * (n + 0.03)) / 6,
      );
  }
  return (
    <section className={demo ? "demo" : "story"} ref={ref}>
      <div className="stage">
        <div className="visual">
          {i === 0 || i >= 4 ? (
            <Sample paused={paused} split={i === 0 ? 100 : split} />
          ) : (
            <Face
              paused={paused}
              mode={[0, 2, 1, 2 * f][i]}
              wire={i === 2}
              turn={i === 2 ? (f - 0.5) * 0.6 : 0}
            />
          )}
          {i >= 4 && (
            <>
              <div className="divider" style={{ left: split + "%" }}>
                <ChevronsLeftRight />
              </div>
              <input
                className="mask"
                type="range"
                aria-label="Compare original and result"
                value={split}
                onChange={(e) => {
                  slide(+e.target.value);
                }}
              />
              <div className="badges">
                <small>Original</small>
                <small>Result</small>
              </div>
            </>
          )}
        </div>
        <div className="storytext">
          <div className="eyebrow">0{i + 1} / 06　·　Simulated demo</div>
          <h2 key={i}>{titles[i]}.</h2>
          <p>{detail[i]}</p>
          <div className="steps">
            {titles.map((t, n) => (
              <button
                key={t}
                title={t}
                aria-label={t}
                className={n <= i ? "lit" : ""}
                onClick={() => go(n)}
              />
            ))}
          </div>
          <div className="row">
            <button
              title="Previous scene"
              disabled={!i}
              onClick={() => go(i - 1)}
            >
              <ChevronLeft />
            </button>
            <button
              title={paused ? "Play" : "Pause"}
              onClick={() => pause(!paused)}
            >
              {paused ? <Play /> : <Pause />}
            </button>
            {i < 5 ? (
              <button title="Next scene" onClick={() => go(i + 1)}>
                <ChevronRight />
              </button>
            ) : (
              <Launch />
            )}
          </div>
        </div>
      </div>
    </section>
  );
}
export function Home({ modal }) {
  const [mode, setMode] = useState(1);
  return (
    <>
      <section className="hero">
        <div className="art">
          <Face mode={mode} />
        </div>
        <div className="intro">
          <div className="eyebrow">
            <span />
            New Face. Same Motion.
          </div>
          <h1>
            Change the Face.
            <br />
            Preserve the
            <br />
            <em>Performance.</em>
          </h1>
          <p>
            Transform facial identities in videos while preserving every
            movement, expression and moment.
          </p>
          <div className="actions">
            <Launch />
            <button className="watch" onClick={() => modal(<Story demo />)}>
              <Play fill="currentColor" />
              Watch Transformation
            </button>
          </div>
        </div>
        <div className="switcher">
          {["Original", "AI Mesh", "Result"].map((t, i) => {
            let Icon = [UserRound, ScanFace, Sparkles][i];
            return (
              <button
                key={t}
                aria-pressed={mode === i}
                onClick={() => setMode(i)}
              >
                <Icon />
                {t}
              </button>
            );
          })}
        </div>
        <div className="bottom">
          <a href="#how">
            <ArrowDown /> Scroll to explore
          </a>
          <span>
            <i />
            Simulated preview
          </span>
        </div>
      </section>
      <Story />
    </>
  );
}
export function Features() {
  return (
    <main className="page">
      <div className="eyebrow">Studio features</div>
      <h2>Control every detail.</h2>
      {[
        [
          "Identity mapping",
          "Assign a portrait to each sample face track, then tune identity strength and expression preservation.",
        ],
        [
          "Light and texture",
          "Set skin tone, edge blending, detail restoration and lighting preferences for your local AI render.",
        ],
        [
          "Motion and timing",
          "Review local footage frame by frame, inspect the audio waveform and trim the performance.",
        ],
        [
          "Private projects",
          "Save drafts in this browser, duplicate creative variations and configure export presets.",
        ],
      ].map(([t, d], i) => (
        <a className="feature" key={t} href={i === 3 ? "#projects" : "#studio"}>
          <b>0{i + 1}</b>
          <h3>{t}</h3>
          <p>{d}</p>
          <ArrowRight />
        </a>
      ))}
      <p>
        Face detection, tracking, replacement, and MP4 export run locally in
        this research preview. The landing page hero preview uses a simulated
        demo clip.
      </p>
      <Launch />
    </main>
  );
}
