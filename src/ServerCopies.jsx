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
import {
  buildCopyActionViewModel,
  buildServerCopiesViewModel,
  canRunServerCopyWrite,
  createRequestGuard,
  guardLiveServerCopyAction,
  loadCopyActionStatus,
  loadServerCopiesSnapshot,
} from "./serverStatus";

export function CopyAction({ p, modal, done, api, initialSnapshot }) {
  const [statusSnap, setStatusSnap] = useState(() =>
      initialSnapshot === undefined ? null : initialSnapshot,
    ),
    [checking, setChecking] = useState(initialSnapshot === undefined),
    [actionStatus, setActionStatus] = useState(""),
    [busy, wait] = useState(false),
    [saved, finish] = useState(false),
    [revision, setRevision] = useState(0);
  const controller = useRef(null);
  const guardRef = useRef(null);
  if (!guardRef.current) guardRef.current = createRequestGuard();
  const liveRef = useRef({
    snapshot: statusSnap,
    checking,
    busy,
    saved,
    mounted: true,
  });
  liveRef.current.snapshot = statusSnap;
  liveRef.current.checking = checking;
  liveRef.current.busy = busy;
  liveRef.current.saved = saved;

  useEffect(() => {
    if (initialSnapshot !== undefined && revision === 0) return undefined;
    const req = guardRef.current.next();
    setChecking(true);
    loadCopyActionStatus({
      signal: req.signal,
      fetchHealth: api?.health || health,
    }).then((next) => {
      if (!req.isCurrent() || next.aborted) return;
      setStatusSnap(next);
      setChecking(false);
    });
    return () => guardRef.current.cancel();
  }, [revision]);

  useEffect(
    () => () => {
      liveRef.current.mounted = false;
      controller.current?.abort();
    },
    [],
  );

  const vm = buildCopyActionViewModel(statusSnap, {
    checking,
    busy,
    saved,
    actionStatus,
  });
  const snapshotFn = api?.snapshot || snapshot;

  async function save() {
    const live = liveRef.current;
    if (
      !live.mounted ||
      live.busy ||
      live.saved ||
      !canRunServerCopyWrite(live.snapshot, { checking: live.checking })
    ) {
      return;
    }
    const ctrl = new AbortController();
    controller.current = ctrl;
    wait(true);
    setActionStatus("Saving authorized media and settings…");
    try {
      await snapshotFn(p, ctrl.signal);
      if (!liveRef.current.mounted) return;
      finish(true);
      setActionStatus("Copy saved. Open or delete it in Settings.");
    } catch (e) {
      if (liveRef.current.mounted) {
        setActionStatus(
          ctrl.signal.aborted
            ? "Save cancelled. Check Settings for any completed copy."
            : e.message,
        );
      }
    } finally {
      if (controller.current === ctrl) controller.current = null;
      if (liveRef.current.mounted) wait(false);
    }
  }

  const generated = Boolean(p.generatedJob?.state === "completed");
  return (
    <div className="progress">
      <div className="eyebrow">{vm.eyebrow}</div>
      <h3>Save local server copy</h3>
      <p>{vm.description}</p>
      {vm.showSnapshotNote && (
        <p>
          This saves a server project snapshot and shares uploaded files. Their
          existing expiry stays in effect. Delete snapshots in My Projects.
        </p>
      )}
      <p role="status">{vm.statusText}</p>
      <div className="row">
        {!saved && (
          <button
            className="primary"
            disabled={!busy && !vm.canSave}
            onClick={busy ? () => controller.current?.abort() : save}
          >
            {busy ? "Cancel save" : "Save to local server"}
          </button>
        )}
        {vm.canRetry && (
          <button
            onClick={() => {
              setActionStatus("");
              setRevision((v) => v + 1);
            }}
          >
            Retry check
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

export function ServerCopies({ edit, modal, api, initialSnapshot }) {
  const [statusSnap, setStatusSnap] = useState(() =>
      initialSnapshot === undefined ? null : initialSnapshot,
    ),
    [checking, setChecking] = useState(initialSnapshot === undefined),
    [actionStatus, setActionStatus] = useState(""),
    [offset, page] = useState(0),
    [working, busy] = useState(false),
    [revision, setRevision] = useState(0);
  const control = useRef(null);
  const guardRef = useRef(null);
  if (!guardRef.current) guardRef.current = createRequestGuard();
  const liveRef = useRef({
    snapshot: statusSnap,
    checking,
    working,
    mounted: true,
  });
  liveRef.current.snapshot = statusSnap;
  liveRef.current.checking = checking;
  liveRef.current.working = working;

  useEffect(() => {
    if (initialSnapshot !== undefined && revision === 0 && offset === 0) {
      return undefined;
    }
    const req = guardRef.current.next();
    setChecking(true);
    loadServerCopiesSnapshot({
      offset,
      signal: req.signal,
      fetchHealth: api?.health || health,
      fetchProjects: api?.listProjects || listProjects,
    }).then((next) => {
      if (!req.isCurrent() || next.aborted) return;
      setStatusSnap(next);
      setChecking(false);
    });
    return () => guardRef.current.cancel();
  }, [offset, revision]);

  useEffect(
    () => () => {
      liveRef.current.mounted = false;
      control.current?.abort();
    },
    [],
  );

  const vm = buildServerCopiesViewModel(statusSnap, {
    checking,
    working,
    offset,
    actionStatus,
  });
  const deleteProjectFn = api?.deleteProject || deleteProject;
  const restoreFn = api?.restore || restore;
  const getProjectFn = api?.getProject || getProject;
  const createProjectFn = api?.createProject || createProject;
  const patchProjectFn = api?.patchProject || patchProject;

  function updateItems(updater) {
    setStatusSnap((prev) =>
      prev && prev.status === "full"
        ? { ...prev, items: updater(prev.items || []) }
        : prev,
    );
  }

  function handleStaleDialog() {
    modal(null);
    if (liveRef.current.mounted) {
      setActionStatus(
        "Server copy action cancelled because backend status changed.",
      );
    }
  }

  const act = guardLiveServerCopyAction(
    () => liveRef.current,
    async (item, remove) => {
      modal(null);
      const c = new AbortController();
      control.current = c;
      busy(true);
      setActionStatus(remove ? "Deleting…" : "Loading media…");
      try {
        if (remove) {
          await deleteProjectFn(item.id, c.signal);
          if (!liveRef.current.mounted) return;
          updateItems((a) => a.filter((i) => i.id !== item.id));
          setActionStatus("Server copy deleted.");
        } else {
          const restored = await restoreFn(item.id, c.signal);
          if (liveRef.current.mounted) edit(restored);
        }
      } catch (e) {
        if (liveRef.current.mounted) {
          setActionStatus(
            c.signal.aborted
              ? "Request cancelled. Refresh to confirm the saved state."
              : e.message,
          );
        }
      } finally {
        if (control.current === c) control.current = null;
        if (liveRef.current.mounted) busy(false);
      }
    },
    handleStaleDialog,
  );

  function manage(item, duplicate) {
    const live = liveRef.current;
    if (
      !live.mounted ||
      live.working ||
      !canRunServerCopyWrite(live.snapshot, { checking: live.checking })
    ) {
      return;
    }
    const submitEdit = guardLiveServerCopyAction(
      () => liveRef.current,
      async (name, permission) => {
        const c = new AbortController();
        control.current = c;
        modal(null);
        busy(true);
        try {
          if (duplicate) {
            const {
              data: { video_id, assignments, start, end, settings, output },
            } = await getProjectFn(item.id, c.signal);
            const { data } = await createProjectFn(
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
            if (!liveRef.current.mounted) return;
            updateItems((prev) => [data, ...prev]);
          } else {
            const { data } = await patchProjectFn(item.id, { name }, c.signal);
            if (!liveRef.current.mounted) return;
            updateItems((prev) => [
              data,
              ...prev.filter((x) => x.id !== item.id),
            ]);
          }
          setActionStatus(
            duplicate
              ? "Snapshot duplicated. Uploaded media is shared."
              : "Snapshot renamed.",
          );
        } catch (err) {
          if (!c.signal.aborted && liveRef.current.mounted) {
            setActionStatus(err.message);
          }
        } finally {
          if (control.current === c) control.current = null;
          if (liveRef.current.mounted) busy(false);
        }
      },
      handleStaleDialog,
    );
    modal(
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const name = e.currentTarget.elements.name.value.trim();
          if (!name) return;
          const permission = e.currentTarget.elements.authorized?.checked;
          submitEdit(name, permission);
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
    const live = liveRef.current;
    if (
      !live.mounted ||
      live.working ||
      !canRunServerCopyWrite(live.snapshot, { checking: live.checking })
    ) {
      return;
    }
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
      <p role={vm.isError ? "alert" : "status"}>{vm.statusText}</p>
      {vm.canRetry && (
        <button
          onClick={() => {
            setActionStatus("");
            setRevision((v) => v + 1);
          }}
        >
          Retry
        </button>
      )}
      {working && (
        <button onClick={() => control.current?.abort()}>Cancel request</button>
      )}
      {vm.items.map((item) => (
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
              disabled={!vm.canInteract || !item.video_id}
              onClick={() => confirm(item, false)}
            >
              Open
            </button>
            <button
              disabled={!vm.canInteract}
              onClick={() => manage(item, false)}
            >
              Rename
            </button>
            <button
              disabled={!vm.canInteract || !item.video_id}
              onClick={() => manage(item, true)}
            >
              Duplicate
            </button>
            <button
              disabled={!vm.canInteract}
              onClick={() => confirm(item, true)}
            >
              Delete
            </button>
          </div>
        </section>
      ))}
      {vm.showPrevious && (
        <button
          disabled={!vm.canInteract}
          onClick={() => {
            const live = liveRef.current;
            if (
              live.mounted &&
              !live.working &&
              canRunServerCopyWrite(live.snapshot, { checking: live.checking })
            ) {
              page(Math.max(0, offset - 25));
            }
          }}
        >
          Previous
        </button>
      )}
      {vm.showNext && (
        <button
          disabled={!vm.canInteract}
          onClick={() => {
            const live = liveRef.current;
            if (
              live.mounted &&
              !live.working &&
              canRunServerCopyWrite(live.snapshot, { checking: live.checking })
            ) {
              page(offset + 25);
            }
          }}
        >
          Next
        </button>
      )}
    </section>
  );
}
