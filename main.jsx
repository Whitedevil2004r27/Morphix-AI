import React, { useEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import { loadDrafts, persist, restoreInputs } from "./src/drafts";
import { blank } from "./src/blank";
import { checkPreview, getJob, downloadOutput } from "./src/api/jobs";
import {
  ArrowUpRight,
  Menu,
  X,
  Plus,
  Copy,
  Trash2,
  Pencil,
  Film,
  Search,
  Settings,
  User,
  FolderOpen,
} from "lucide-react";
const chunk = (loader, name) =>
  React.lazy(() => loader().then((m) => ({ default: m[name] })));
const landing = () => import("./Home"),
  editor = () => import("./Studio");
const Home = chunk(landing, "Home"),
  Story = chunk(landing, "Story"),
  Features = chunk(landing, "Features");
const ServerCopies = chunk(() => import("./src/ServerCopies"), "ServerCopies");
const Studio = React.lazy(editor),
  Export = chunk(editor, "Export"),
  Diagnostics = chunk(() => import("./src/StudioTools"), "Diagnostics");
import "@fontsource-variable/inter";
import "./style.css";
import "./editor.css";
const links = {
  home: "Home",
  how: "How It Works",
  studio: "AI Studio",
  features: "Features",
  projects: "My Projects",
};
const other = {
  profile: "User Profile",
  settings: "Settings",
  export: "Export Studio",
  privacy: "Privacy Policy",
  terms: "Terms of Use",
  responsible: "Responsible AI Guidelines",
};
const info = {
  privacy: [
    [
      "Local media",
      "Previews and browser drafts stay in this browser. Save to local server sends the video, assigned portraits, permission confirmation and settings to the local API on this computer. No media goes to a remote AI service.",
    ],
    [
      "Storage and deletion",
      "New drafts store edit settings and local media identifiers in IndexedDB. Earlier drafts may include files. After refresh, reselect unuploaded files. Authorized inputs can reload from the local API until expiry. Other users of this browser profile can access them. Delete drafts in My Projects. Delete server copies in Settings before clearing site data. Clearing site data removes the browser access key and browser drafts, but leaves server copies on disk. Server media expires under the configured retention policy. Project metadata remains until deleted. Drafts autosave locally. Wait for Saved locally before closing.",
    ],
  ],
  terms: [
    [
      "Your work",
      "Only use footage and identities you have permission to edit. You retain responsibility for rights, disclosures and distribution.",
    ],
    [
      "Preview limitations",
      "AI processing and MP4 exports run locally. There are no cloud backups. Keep your original files separately.",
    ],
  ],
  responsible: [
    [
      "Get explicit permission",
      "Agree on the intended context and audience with each person depicted. Stop using their likeness if permission is withdrawn.",
    ],
    [
      "Prevent harm",
      "Never impersonate people, fabricate evidence, commit fraud, harass others or create non-consensual intimate material.",
    ],
    [
      "Disclose edits",
      "Clearly label synthetic media wherever it is shared. Keep the original recording available for context.",
    ],
  ],
};
function Dialog({ children, close }) {
  const d = useRef();
  useEffect(() => {
    const previous = document.activeElement,
      dialog = d.current;
    dialog.showModal();
    return () => {
      dialog.close();
      previous?.focus?.({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={d}
      aria-label="Morphix dialog"
      onCancel={close}
      onClick={(e) => e.target === d.current && close()}
    >
      <div className="inside">
        <button className="close" aria-label="Close" onClick={close}>
          <X />
        </button>
        {children}
      </div>
    </dialog>
  );
}
function Projects({ all, edit, store, modal, remove }) {
  const [q, query] = useState(""),
    [filter, show] = useState("Recent"),
    [sort, order] = useState("Last edited");
  let list = all
    .filter(
      (p) =>
        p.name.toLowerCase().includes(q.toLowerCase()) &&
        (filter === "Recent" ||
          Boolean(p.generatedJob) === (filter === "Completed")),
    )
    .sort((a, b) =>
      sort === "Name" ? a.name.localeCompare(b.name) : b.date - a.date,
    );
  return (
    <main className="page">
      <div className="eyebrow">Local workspace</div>
      <div className="row spread">
        <h2>My Projects</h2>
        <button
          className="primary"
          onClick={() => edit({ ...blank(), date: Date.now() })}
        >
          <Plus />
          New project
        </button>
      </div>
      <div className="row tools">
        <Search />
        <input
          aria-label="Search projects"
          placeholder="Search projects"
          value={q}
          onChange={(e) => query(e.target.value)}
        />
        {["Recent", "Drafts", "Completed"].map((f) => (
          <button aria-pressed={filter === f} key={f} onClick={() => show(f)}>
            {f}
          </button>
        ))}
        <select
          aria-label="Sort"
          value={sort}
          onChange={(e) => order(e.target.value)}
        >
          <option>Last edited</option>
          <option>Name</option>
        </select>
      </div>
      {!list.length && (
        <div className="empty">
          <FolderOpen size={40} />
          <h3>
            {q
              ? "No matching projects"
              : filter === "Completed"
                ? "No completed renders"
                : "No saved projects yet"}
          </h3>
          <p>
            {filter === "Completed"
              ? "No completed generations in this workspace yet."
              : "Save a draft in AI Studio to keep it on this device."}
          </p>
        </div>
      )}
      <div className="cards">
        {list.map((p) => (
          <article key={p.id}>
            <button
              className="thumb"
              title="Continue editing"
              onClick={() => edit(p)}
            >
              {p.thumb ? <img src={p.thumb} alt={p.name} /> : <Film />}
            </button>
            <h3>{p.name}</h3>
            <small>
              {p.generatedJob
                ? "Completed"
                : p.pendingGeneration || p.pendingDetection
                  ? "Processing"
                  : "Draft"}{" "}
              · {new Date(p.date).toLocaleString()}
            </small>
            <div className="row">
              <button onClick={() => edit(p)}>Edit</button>
              <button
                aria-label="Rename draft"
                title="Rename"
                onClick={() =>
                  modal(
                    <form
                      onSubmit={(e) => {
                        e.preventDefault();
                        store({
                          ...p,
                          name: e.target.elements.title.value.trim() || p.name,
                        });
                        modal(null);
                      }}
                    >
                      <h3>Rename project</h3>
                      <input
                        required
                        name="title"
                        maxLength="80"
                        defaultValue={p.name}
                      />
                      <button className="primary">Rename</button>
                    </form>,
                  )
                }
              >
                <Pencil />
              </button>
              <button
                aria-label="Duplicate draft"
                title="Duplicate"
                onClick={() =>
                  store({
                    ...p,
                    id: crypto.randomUUID(),
                    name: p.name.slice(0, 74) + " copy",
                    consent: false,
                    reviewed: false,
                    pendingGeneration: null,
                    submittingProject: null,
                    pendingDetection: null,pendingScan:null,
                    serverProjectId: null,
                    generatedJob: null,
                    generatedVideo: null,
                  })
                }
              >
                <Copy />
              </button>
              <button
                aria-label="Delete draft"
                title="Delete"
                onClick={() =>
                  modal(
                    <div className="confirm">
                      <h3>Delete {p.name}?</h3>
                      <p>
                        This removes the draft and its saved media from this
                        browser.
                      </p>
                      <button className="danger" onClick={() => remove(p.id)}>
                        Delete project
                      </button>
                    </div>,
                  )
                }
              >
                <Trash2 />
              </button>
            </div>
          </article>
        ))}
      </div>
      <ServerCopies edit={edit} modal={modal} />
    </main>
  );
}
function Extra({ route, reduced, toggle, edit, modal }) {
  let signup = route === "signup";
  return (
    <main className="page narrow">
      <div className="eyebrow">Morphix AI</div>
      <h2>{other[route] || (signup ? "Create Account" : "Sign In")}</h2>
      {info[route] ? (
        info[route].map(([h, p]) => (
          <section key={h}>
            <h3>{h}</h3>
            <p>{p}</p>
          </section>
        ))
      ) : route === "profile" ? (
        <>
          <User />
          <h3>Local guest</h3>
          <p>
            No account connected. Manage browser drafts in My Projects and local
            server copies in Settings.
          </p>
          <a className="btn" href="#projects">
            My Projects
          </a>{" "}
          <a className="btn" href="#settings">
            <Settings />
            Settings
          </a>
        </>
      ) : route === "settings" ? (
        <>
          <label>
            <input type="checkbox" checked={reduced} onChange={toggle} /> Reduce
            motion
          </label>
          <p>
            Stop automatic portrait motion and minimize transitions on this
            device.
          </p>
          <a href="#projects" className="btn">
            Manage local drafts
          </a>
          <Diagnostics />
          <ServerCopies edit={edit} modal={modal} />
        </>
      ) : (
        <>
          <p>
            Account services are offline. You can work locally without an
            account.
          </p>
          <fieldset disabled>
            {signup && <input placeholder="Display name" />}
            <input type="email" placeholder="Email address" />
            <input type="password" placeholder="Password" />
            <button>{signup ? "Create Account" : "Sign In"}</button>
          </fieldset>
          <div className="row">
            <a href="#studio" className="btn primary">
              Continue locally
            </a>
            <a href={signup ? "#signin" : "#signup"}>
              {signup ? "Sign In" : "Create Account"}
            </a>
          </div>
        </>
      )}
    </main>
  );
}
function App() {
  const [ready, loaded] = useState(false),
    [saveState, status] = useState("Opening drafts…");
  const lastSaved = useRef(null),
    history = useRef({ past: [], future: [] }),
    playhead = useRef(null),
    current = useRef(null);
  const [route, go] = useState(location.hash.slice(1) || "home"),
    [menu, open] = useState(false),
    [dialog, modal] = useState(null),
    [all, list] = useState([]),
    [p, project] = useState(blank),
    [notice, tell] = useState(""),
    [scrolled, scroll] = useState(false),
    [reduced, motion] = useState(localStorage.motion === "off");
  useEffect(() => {
    function nav() {
      go(location.hash.slice(1) || "home");
      open(false);
      modal(null);
      window.scrollTo(0, 0);
    }
    function check() {
      scroll(scrollY > 40);
    }
    window.addEventListener("hashchange", nav);
    window.addEventListener("scroll", check);
    loadDrafts()
      .then((items) => {
        list(items);
        const last = items.find((x) => x.id === localStorage.morphixActive);
        if (last) {
          lastSaved.current = last;
          project(last);
        }
        status(last ? "Saved locally" : "New project");
      })
      .catch(() => status("Browser storage unavailable"))
      .finally(() => loaded(true));
    function pointer(e) {
      if (
        document.body.classList.contains("reduced") ||
        e.target.closest(".editor")
      )
        return;
      if (e.pointerType !== "mouse") return;
      let b = e.target.closest(".primary");
      if (b) {
        let rect = b.getBoundingClientRect();
        b.style.translate =
          (e.clientX - rect.left - rect.width / 2) * 0.045 +
          "px " +
          (e.clientY - rect.top - rect.height / 2) * 0.08 +
          "px";
        b.onpointerleave = () => (b.style.translate = "");
      }
    }
    document.addEventListener("pointermove", pointer);
    return () => {
      document.removeEventListener("pointermove", pointer);
      window.removeEventListener("scroll", check);
      window.removeEventListener("hashchange", nav);
    };
  }, []);
  useEffect(() => {
    document.body.classList.toggle("reduced", reduced);
  }, [reduced]);
  useEffect(() => {
    let id = setTimeout(() => tell(""), 3300);
    return () => clearTimeout(id);
  }, [notice]);
  current.current = p;
  function editProject(item) {
    if (
      p.id !== item.id &&
      p !== lastSaved.current &&
      (p.video || p.date || p.name !== "Untitled project")
    )
      store(p, true);
    history.current = { past: [], future: [] };
    localStorage.morphixActive = item.id;
    project({ ...item, consent: false, generatedVideo: null });
    location.hash = "studio";
  }
  const revision = (x) => ({
    settings: x.settings,
    start: x.start,
    end: x.end,
  });
  function update(patch, record = true) {
    const before = current.current;
    if (before.id !== p.id) return;
    const fields = Object.keys(patch).filter((k) => patch[k] !== before[k]);
    if (!fields.length) return;
    const affects = fields.some(
      (k) =>
        [
          "video",
          "settings",
          "start",
          "end",
          "detectionId",
          "refsByTrack",
          "serverRefIds",
          "refValidation",
          "multiple",
        ].includes(k) ||
        (k === "activeTrackId" && !before.multiple),
    );
    if (fields.includes("video")) {playhead.current=null;history.current = { past: [], future: [] };}
    else if (
      record &&
      fields.some((k) => ["settings", "start", "end"].includes(k))
    ) {
      history.current.past = [
        ...history.current.past.slice(-39),
        revision(before),
      ];
      history.current.future = [];
    }
    const next = { ...before, ...patch };
    if (affects)
      Object.assign(next, {
        reviewed: false,
        generatedVideo: null,
        generatedJob: null,
        pendingGeneration: null,
        submittingProject: null,
        serverProjectId: null,
      });
    if (fields.includes("video"))
      Object.assign(next, { pendingDetection: null,pendingScan:null, sourceFps: null });
    current.current = next;
    project(next);
    return next;
  }
  function travel(back) {
    const h = history.current,
      from = back ? h.past : h.future;
    if (from.length) {
      (back ? h.future : h.past).push(revision(p));
      update(from.pop(), false);
    }
  }
  async function store(data, quiet = false) {
    const item = {
      ...data,
      name: data.name.trim() || "Untitled project",
      date: Date.now(),
    };
    try {
      if (current.current === data) status("Saving…");
      await persist(item);
      list((a) => [
        { ...item, consent: false, generatedVideo: null },
        ...a.filter((x) => x.id !== item.id),
      ]);
      if (current.current === data) {
        lastSaved.current = data;
        status("Saved locally");
      }
      if (!quiet) tell("Draft saved on this device");
      return true;
    } catch {
      if (current.current === data) status("Save failed");
      tell("Save failed. Check browser storage.");
    }
  }
  useEffect(() => {
    if (!ready || p.restoreInputs || p === lastSaved.current) return;
    if (
      !p.video &&
      p.name === "Untitled project" &&
      !p.date &&
      !all.some((x) => x.id === p.id)
    ) {
      status("New project");
      return;
    }
    localStorage.morphixActive = p.id;
    status("Unsaved changes");
    let flushed = false;
    const flush = () => {
      if (!flushed) store(p, true);
      flushed = true;
    };
    const timer = setTimeout(
      flush,
      p.pendingDetection || p.pendingGeneration || p.generatedJob ? 250 : 350,
    );
    window.addEventListener("pagehide", flush);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("pagehide", flush);
    };
  }, [ready, p]);
  // The workspace key never travels through React state or the draft record.
  useEffect(() => {
    function changed(e) {
      if (e.key === null || e.key === "morphix.workspace.v1") {
        modal(null);
        location.reload();
      }
    }
    window.addEventListener("storage", changed);
    return () => window.removeEventListener("storage", changed);
  }, []);
  const [restoreError, setRestoreError] = useState(false);
  const [attempt, retry] = useState(0);
  const inEditor = ["studio", "export"].includes(route);
  useEffect(() => {
    if (!ready || !inEditor || !p.restoreInputs) return;
    const ctrl = new AbortController();
    setRestoreError(false);
    restoreInputs(p, ctrl.signal)
      .then((item) => {
        if (ctrl.signal.aborted || current.current.id !== p.id) return;
        lastSaved.current = item;
        project(item);
        status("Saved locally");
      })
      .catch(() => {
        if (!ctrl.signal.aborted) setRestoreError(true);
      });
    return () => ctrl.abort();
  }, [ready, inEditor, p.id, p.restoreInputs, attempt]);

  // Revalidate the active master on focus, periodically and on every download.
  useEffect(() => {
    if (!ready || !inEditor || p.restoreInputs || !p.generatedJob?.id) return;
    const ctrl = new AbortController(),
      id = p.generatedJob.id;
    let checking = false,
      timer;
    function live() {
      return (
        !ctrl.signal.aborted &&
        current.current.id === p.id &&
        current.current.generatedJob?.id === id
      );
    }
    async function refresh() {
      if (checking || !live()) return;
      checking = true;
      clearTimeout(timer);
      try {
        if (current.current.generatedVideo) {
          await checkPreview(id, ctrl.signal);
        } else {
          const { data: job } = await getJob(id, ctrl.signal);
          if (!live()) return;
          if (
            job.id !== id ||
            (job.start_sec != null && Math.abs(job.start_sec - p.start) > 0.001) ||
            (p.end != null && job.end_sec != null && Math.abs(job.end_sec - p.end) > 0.001) ||
            job.state !== "completed" ||
            !job.output_url ||
            !(job.replaced_frames > 0) ||
            (p.serverProjectId && job.project_id !== p.serverProjectId)
          ) {
            update({
              generatedVideo: null,
              generatedJob: null,
              reviewed: false,
            });
            return;
          }
          const { data: blob } = await downloadOutput(id, ctrl.signal);
          if (live()) update({ generatedVideo: blob, generatedJob: job });
        }
      } catch (e) {
        if (live()) {
          const denied = [401, 403, 404, 409, 410].includes(e.status);
          update({
            generatedVideo: null,
            ...(denied ? { generatedJob: null, reviewed: false } : {}),
          });
          tell(
            denied
              ? "Preview permission expired or output removed."
              : "Preview offline. Reconnecting…",
          );
        }
      } finally {
        checking = false;
        if (live()) timer = setTimeout(refresh, 5000);
      }
    }
    refresh();
    window.addEventListener("focus", refresh);
    return () => {
      ctrl.abort();
      clearTimeout(timer);
      window.removeEventListener("focus", refresh);
    };
  }, [ready, p.id, p.restoreInputs, p.generatedJob?.id, route]);
  async function remove(id) {
    try {
      await persist({ id }, true);
      list((a) => a.filter((x) => x.id !== id));
      if (p.id === id) {
        localStorage.removeItem("morphixActive");
        history.current = { past: [], future: [] };
        project(blank());
      }
      modal(null);
    } catch {
      tell("Unable to delete draft");
    }
  }
  const props = {
    playhead,p,
    update,
    saveState,
    travel,
    canUndo: !!history.current.past.length,
    canRedo: !!history.current.future.length,
    store,
    modal,
    tell,
  };
  return (
    <>
      <header
        className={
          (scrolled || route !== "home" ? "solid " : "") +
          (route === "studio" ? "compact" : "")
        }
      >
        <a href="#home" className="brand">
          <img src="/mark.svg" alt="" />
          Morphix <span>AI</span>
        </a>
        <nav className={menu ? "open" : ""}>
          {Object.entries({
            ...links,
            ...(menu ? { profile: "Profile", settings: "Settings" } : {}),
          }).map(([k, t]) => (
            <a
              key={k}
              onClick={() => open(false)}
              aria-current={route === k ? "page" : undefined}
              href={"#" + k}
            >
              {t}
            </a>
          ))}
        </nav>
        <div className="row">
          <a className="signin" href="#profile">
            Local profile
          </a>
          {route === "studio" ? (
            <a href="#settings" title="Settings" aria-label="Settings">
              <Settings />
            </a>
          ) : (
            <a className="btn primary launch" href="#studio">
              Launch Studio <ArrowUpRight />
            </a>
          )}
          <button
            className="menu"
            aria-label="Menu"
            aria-expanded={menu}
            onClick={() => open(!menu)}
          >
            {menu ? <X /> : <Menu />}
          </button>
        </div>
      </header>
      <React.Suspense
        fallback={
          <main className="page" role="status">
            Opening workspace…
          </main>
        }
      >
        <div key={route} className="route">
          {!ready && ["studio", "export", "projects"].includes(route) ? (
            <main className="page">Opening projects…</main>
          ) : inEditor && p.restoreInputs ? (
            <main className="page narrow" role="status">
              {restoreError ? (
                <>
                  <p>
                    Local inputs unavailable. Check connection, permission or
                    retention. Your saved edits are intact.
                  </p>
                  <button onClick={() => retry((x) => x + 1)}>
                    Retry restore
                  </button>
                  <button onClick={() => editProject(blank())}>
                    New project
                  </button>
                </>
              ) : (
                "Restoring authorized local inputs…"
              )}
            </main>
          ) : route === "home" ? (
            <Home modal={modal} />
          ) : route === "how" ? (
            <Story />
          ) : route === "features" ? (
            <Features />
          ) : route === "studio" ? (
            <Studio key={p.id} {...props} />
          ) : route === "projects" ? (
            <Projects {...{ all, modal, store, remove }} edit={editProject} />
          ) : route === "export" ? (
            <Export {...props} />
          ) : (
            <Extra
              route={route}
              modal={modal}
              edit={editProject}
              reduced={reduced}
              toggle={() => {
                localStorage.motion = reduced ? "on" : "off";
                motion(!reduced);
              }}
            />
          )}
        </div>
      </React.Suspense>
      {route !== "studio" && (
        <footer>
          <a href="#home" className="brand">
            <img src="/mark.svg" alt="" />
            Morphix AI
          </a>
          {Object.entries(other).map(([k, t]) => (
            <a key={k} href={"#" + k}>
              {t}
            </a>
          ))}
        </footer>
      )}
      {dialog && <Dialog close={() => modal(null)}>{dialog}</Dialog>}
      {notice && (
        <div className="toast" role="status">
          {notice}
        </div>
      )}
    </>
  );
}
createRoot(document.getElementById("root")).render(<App />);
