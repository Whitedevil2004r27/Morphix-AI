import React, { useState, useEffect, useRef } from "react";
import { health } from "./api/client";
import {
  createProject,
  getProject,
  patchProject,
  deleteProject,
  listProjects,
  restore,
  snapshot,
} from "./api/projects";

export function CopyAction({ p, modal, done }) {
  const [info, set] = useState(null),
    [status, state] = useState("Checking local API…"),
    [busy, wait] = useState(false),
    [saved, finish] = useState(false);
  const controller = useRef();
  useEffect(() => {
    const signal = AbortSignal.timeout(5000);
    health(signal)
      .then((r) => {
        set(r.data);
        state("");
      })
      .catch(() => state("Local API offline. Browser drafts still work."));
    return () => controller.current?.abort();
  }, []);
  async function save() {
    controller.current = new AbortController();
    wait(true);
    state("Saving authorized media and settings…");
    try {
      await snapshot(p, controller.current.signal);
      finish(true);
      state("Copy saved. Open or delete it in Settings.");
    } catch (e) {
      state(
        controller.current.signal.aborted
          ? "Save cancelled. Check Settings for any completed copy."
          : e.message,
      );
    } finally {
      wait(false);
    }
  }
  const generated = Boolean(p.generatedJob?.state === "completed");
  return (
    <div className="progress">
      <div className="eyebrow">
        {info?.replacement_available
          ? "Local AI engine online"
          : info?.detection_available
            ? "Detection online · Replacement offline"
            : "AI engine offline"}
      </div>
      <h3>Save local server copy</h3>
      <p>
        {info?.replacement_available
          ? "Use Generate Video in the Studio to render an AI preview, or save a separate copy of your project and media to the local API below."
          : info?.detection_available
            ? "Video analysis, face detection, tracking, and portrait validation run locally. AI face replacement requires verified replacement models."
            : "These stages are planned. Local API is currently offline."}
      </p>
      {info && !saved && (
        <p>
          This saves a server project snapshot and shares uploaded files. Their
          existing expiry stays in effect. Delete snapshots in My Projects.
        </p>
      )}
      <p role="status">{status}</p>
      <div className="row">
        {!saved && (
          <button
            className="primary"
            disabled={!info}
            onClick={busy ? () => controller.current?.abort() : save}
          >
            {busy ? "Cancel save" : "Save to local server"}
          </button>
        )}
        <button
          disabled={busy}
          onClick={() => {
            modal(null);
            if (generated) done();
          }}
        >
          {generated ? "Configure export" : "Back to editing"}
        </button>
      </div>
    </div>
  );
}
export function ServerCopies({ edit, modal }) {
  const [items, list] = useState([]),
    [status, state] = useState("Checking local API…"),
    [offset, page] = useState(0),
    [working, busy] = useState(false);
  const control = useRef();
  useEffect(() => {
    const c = new AbortController();
    listProjects(c.signal, offset)
      .then((r) => {
        list(r.data);
        state(r.data.length ? "" : "No server copies on this page.");
      })
      .catch((e) => {
        if (!c.signal.aborted) state(e.message);
      });
    return () => {
      c.abort();
      control.current?.abort();
    };
  }, [offset]);
  async function act(item, remove) {
    modal(null);
    const c = new AbortController();
    control.current = c;
    busy(true);
    state(remove ? "Deleting…" : "Loading media…");
    try {
      if (remove) {
        await deleteProject(item.id, c.signal);
        list((a) => a.filter((i) => i.id !== item.id));
        state("Server copy deleted.");
      } else edit(await restore(item.id, c.signal));
    } catch (e) {
      state(
        c.signal.aborted
          ? "Request cancelled. Refresh to confirm the saved state."
          : e.message,
      );
    } finally {
      busy(false);
    }
  }
  function manage(item, duplicate) {
    modal(
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          const name = e.currentTarget.elements.name.value.trim();
          if (!name) return;
          const permission = e.currentTarget.elements.authorized?.checked;
          const c = new AbortController();
          control.current = c;
          modal(null);
          busy(true);
          try {
            if (duplicate) {
              const {
                data: { video_id, assignments, start, end, settings, output },
              } = await getProject(item.id, c.signal);
              const { data } = await createProject(
                {
                  name,
                  video_id,
                  assignments,
                  start,
                  end,
                  settings,
                  output,
                  consent: permission === true,
                },
                c.signal,
              );
              list((prev) => [data, ...prev]);
            } else {
              const { data } = await patchProject(item.id, { name }, c.signal);
              list((prev) => [data, ...prev.filter((x) => x.id !== item.id)]);
            }
            state(
              duplicate
                ? "Snapshot duplicated. Uploaded media is shared."
                : "Snapshot renamed.",
            );
          } catch (err) {
            if (!c.signal.aborted) state(err.message);
          } finally {
            busy(false);
          }
        }}
      >
        <h3>{duplicate ? "Duplicate" : "Rename"} server project</h3>
        <label>
          Project title{" "}
          <input
            required
            name="name"
            maxLength="80"
            defaultValue={
              duplicate ? item.name.slice(0, 74) + " copy" : item.name
            }
          />
        </label>
        {duplicate && (
          <label className="consent">
            <input required type="checkbox" name="authorized" />I have
            permission to reuse this video and assigned portraits. Copies share
            files and expiry.
          </label>
        )}
        <button className="primary">
          {duplicate ? "Create copy" : "Save name"}
        </button>
      </form>,
    );
  }
  function confirm(item, remove) {
    modal(
      <div className="confirm">
        <h3>
          {remove ? "Delete" : "Open"} {item.name}?
        </h3>
        <p>
          {remove
            ? "This deletes the snapshot, its renders, export history and unshared uploads. Browser drafts keep local files but may need fresh analysis."
            : "This opens a new browser draft with permission cleared. Settings and trim autosave locally."}
        </p>
        <button
          className={remove ? "danger" : "primary"}
          onClick={() => act(item, remove)}
        >
          {remove ? "Delete server copy" : "Open in studio"}
        </button>
      </div>,
    );
  }
  return (
    <section>
      <h3>Local server copies</h3>
      <p>
        Server project snapshots share uploaded files. Browser drafts and server
        copies are managed separately.
      </p>
      <p role="status">{status}</p>
      {working && (
        <button onClick={() => control.current?.abort()}>Cancel request</button>
      )}
      {items.map((item) => (
        <section
          className="spread"
          key={item.id}
          style={{ paddingBlock: 12, flexWrap: "wrap", gap: 8 }}
        >
          <span style={{ overflowWrap: "anywhere" }}>
            {item.name}
            <br />
            <small>{new Date(item.updated_at).toLocaleString()}</small>
          </span>
          <div className="row">
            <button
              disabled={working || !item.video_id}
              onClick={() => confirm(item, false)}
            >
              Open
            </button>
            <button disabled={working} onClick={() => manage(item, false)}>
              Rename
            </button>
            <button
              disabled={working || !item.video_id}
              onClick={() => manage(item, true)}
            >
              Duplicate
            </button>
            <button disabled={working} onClick={() => confirm(item, true)}>
              Delete
            </button>
          </div>
        </section>
      ))}
      {offset > 0 && (
        <button disabled={working} onClick={() => page(offset - 25)}>
          Previous
        </button>
      )}
      {items.length === 25 && (
        <button disabled={working} onClick={() => page(offset + 25)}>
          Next
        </button>
      )}
    </section>
  );
}
