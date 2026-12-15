import { ServerCopies } from "./src/ServerCopies";
import React, { useEffect, useState, useRef } from "react";
import { createRoot } from "react-dom/client";
import { entries, set, del } from "idb-keyval";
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
import { Home, Story, Features } from "./Home";
import Studio, { Export, blank } from "./Studio";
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
      "Saving a project stores files, settings and thumbnails in this browser’s IndexedDB. Other users of this browser profile can access them. Delete drafts in My Projects. Delete server copies in Settings before clearing site data. Clearing site data removes the browser access key and browser drafts, but leaves server copies on disk. Server media expires under the configured retention policy. Project metadata remains until deleted. Unsaved changes disappear on reload.",
    ],
  ],
  terms: [
    [
      "Your work",
      "Only use footage and identities you have permission to edit. You retain responsibility for rights, disclosures and distribution.",
    ],
    [
      "Preview limitations",
      "This frontend provides local editing and a workflow preview. No accounts, AI processing, remote backups or rendered exports are available. Keep your original files separately.",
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
    d.current.showModal();
    return () => d.current?.close();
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
        filter !== "Completed",
    )
    .sort((a, b) =>
      sort === "Name" ? a.name.localeCompare(b.name) : b.date - a.date,
    );
  return (
    <main className="page">
      <div className="eyebrow">Local workspace</div>
      <div className="row spread">
        <h2>My Projects</h2>
        <button className="primary" onClick={() => edit(blank())}>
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
        <select aria-label="Sort" onChange={(e) => order(e.target.value)}>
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
              ? "Rendering requires a connected AI service."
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
              {p.thumb ? <img src={p.thumb} /> : <Film />}
            </button>
            <h3>{p.name}</h3>
            <small>Draft · {new Date(p.date).toLocaleString()}</small>
            <div className="row">
              <button onClick={() => edit(p)}>Edit</button>
              <button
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
                title="Duplicate"
                onClick={() =>
                  store({
                    ...p,
                    id: crypto.randomUUID(),
                    name: p.name + " copy",
                  })
                }
              >
                <Copy />
              </button>
              <button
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
    entries()
      .then((data) => list(data.map(([, v]) => v)))
      .catch(() => tell("Local storage unavailable"));
    document.addEventListener("pointermove", (e) => {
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
    });
  }, []);
  useEffect(() => {
    document.body.classList.toggle("reduced", reduced);
  }, [reduced]);
  useEffect(() => {
    let id = setTimeout(() => tell(""), 3300);
    return () => clearTimeout(id);
  }, [notice]);
  async function store(data) {
    let item = {
      ...data,
      name: data.name.trim() || "Untitled project",
      date: Date.now(),
    };
    try {
      await set(item.id, item);
      list((a) => [item, ...a.filter((x) => x.id !== item.id)]);
      project((prev) =>
        prev.id === item.id ? { ...prev, name: item.name } : prev,
      );
      tell("Draft saved on this device");
    } catch {
      tell("Save failed. Check available browser storage.");
    }
  }
  async function remove(id) {
    try {
      await del(id);
      list((a) => a.filter((x) => x.id !== id));
      if (p.id === id) project(blank());
      modal(null);
    } catch {
      tell("Unable to delete draft");
    }
  }
  const props = {
    p,
    update: (patch) => project((prev) => ({ ...prev, ...patch })),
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
          <img src="/mark.svg" />
          Morphix <span>AI</span>
        </a>
        <nav className={menu ? "open" : ""}>
          {Object.entries({
            ...links,
            ...(menu
              ? { signin: "Sign In", profile: "Profile", settings: "Settings" }
              : {}),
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
          <a className="signin" href="#signin">
            Sign In
          </a>
          {route === "studio" ? (
            <a href="#settings" title="Settings">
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
      <div key={route} className="route">
        {route === "home" ? (
          <Home modal={modal} />
        ) : route === "how" ? (
          <Story />
        ) : route === "features" ? (
          <Features />
        ) : route === "studio" ? (
          <Studio {...props} />
        ) : route === "projects" ? (
          <Projects
            {...{ all, modal, store, remove }}
            edit={(item) => {
              project(item);
              location.hash = "studio";
            }}
          />
        ) : route === "export" ? (
          <Export {...props} />
        ) : (
          <Extra
            route={route}
            modal={modal}
            edit={(item) => {
              project(item);
              location.hash = "studio";
            }}
            reduced={reduced}
            toggle={() => {
              localStorage.motion = reduced ? "on" : "off";
              motion(!reduced);
            }}
          />
        )}
      </div>
      {route !== "studio" && (
        <footer>
          <a href="#home" className="brand">
            <img src="/mark.svg" />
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
