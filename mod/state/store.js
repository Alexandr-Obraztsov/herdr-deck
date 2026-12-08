// Event-driven state & workflow store for herdr-deck mod.
// Uses watchFolder + readTextFile (zero hc read / exec("cat") polling).
import { checking, exec, home, readTextFile, terminals, watchFolder } from "herdr";

export class DeckStore {
  constructor() {
    this.states = new Map(); // address -> parsed state/<tid>.json
    this.revs = new Map(); // address -> loaded rev string
    this.busyStates = new Set();
    this.workflows = []; // index.json array
    this.workflowDetails = new Map(); // wf_id -> full workflow json
    this.busyWorkflows = new Set();
    this.catalog = null;
    this.catalogBusy = false;
    this.catalogError = null;
    this._watches = [];
    this._closed = false;
  }

  baseDir() {
    return `${home()}/.config/herdr-core/deck`;
  }

  stateDir() {
    return `${this.baseDir()}/state`;
  }

  workflowsDir() {
    return `${this.baseDir()}/workflows`;
  }

  init(cx) {
    if (checking()) return;

    // Initial load of states & workflows
    cx.spawn(async (cx) => {
      await this.refreshAllStates(cx);
      await this.refreshWorkflowIndex(cx);
    });

    // Watch ~/.config/herdr-core/deck/state
    cx.spawn(async (cx) => {
      while (!this._closed) {
        try {
          const w = watchFolder(this.stateDir());
          this._watches.push(w);
          const changed = await w;
          if (this._closed || !changed?.length) break;
          await this.reloadStatePaths(changed, cx);
        } catch {
          await cx.sleep(3000);
        }
      }
    });

    // Watch ~/.config/herdr-core/deck/workflows
    cx.spawn(async (cx) => {
      while (!this._closed) {
        try {
          const w = watchFolder(this.workflowsDir());
          this._watches.push(w);
          const changed = await w;
          if (this._closed || !changed?.length) break;
          await this.refreshWorkflowIndex(cx);
          for (const id of this.workflowDetails.keys()) {
            await this.loadWorkflowDetail(id, cx);
          }
        } catch {
          await cx.sleep(3000);
        }
      }
    });

    // Lightweight check for newly-appeared state_rev labels (e.g. remote machines or pre-watch)
    cx.timer.every(800, (cx) => {
      if (this._closed) return;
      this.syncMissingOrUpdated(terminals(), cx);
    });
  }

  close() {
    this._closed = true;
    for (const w of this._watches) {
      try {
        w.cancel();
      } catch {
        /* ignore */
      }
    }
    this._watches = [];
  }

  async refreshAllStates(cx) {
    for (const term of terminals()) {
      await this.loadStateForTerminal(term, cx);
    }
  }

  syncMissingOrUpdated(allTerms, cx) {
    const live = new Set(allTerms.map((t) => t.address));
    for (const k of this.states.keys()) {
      if (!live.has(k)) {
        this.states.delete(k);
        this.revs.delete(k);
      }
    }
    for (const term of allTerms) {
      const rev = term.labels?.state_rev;
      if (rev && rev !== this.revs.get(term.address) && !this.busyStates.has(term.address)) {
        cx.spawn(async (cx) => this.loadStateForTerminal(term, cx));
      }
    }
  }

  async reloadStatePaths(paths, cx) {
    const bySafe = new Map();
    for (const t of terminals()) {
      bySafe.set(t.address.replace(/\//g, "_"), t);
    }
    let updated = false;
    for (const p of paths) {
      if (!p.endsWith(".json")) continue;
      const stem = p.split("/").pop()?.replace(/\.json$/, "");
      const term = stem ? bySafe.get(stem) : null;
      if (term) {
        await this.loadStateForTerminal(term, cx, true);
        updated = true;
      }
    }
    if (!updated) {
      await this.refreshAllStates(cx);
    }
  }

  async loadStateForTerminal(term, cx, force = false) {
    const addr = term.address;
    if (!addr || this.busyStates.has(addr)) return;
    const rev = term.labels?.state_rev ?? null;
    if (!force && rev && rev === this.revs.get(addr)) return;

    this.busyStates.add(addr);
    try {
      const machine = addr.includes("/") ? addr.split("/")[0] : null;
      const safe = addr.replace(/\//g, "_");
      const raw = await readTextFile(`${this.stateDir()}/${safe}.json`, machine ? { on: machine } : undefined);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        this.states.set(addr, parsed);
        this.revs.set(addr, String(rev ?? parsed.rev ?? ""));
        cx?.notify();
      }
    } catch {
      /* ignore malformed or absent state */
    } finally {
      this.busyStates.delete(addr);
    }
  }

  async refreshWorkflowIndex(cx) {
    try {
      const raw = await readTextFile(`${this.workflowsDir()}/index.json`);
      if (!raw) {
        if (this.workflows.length) {
          this.workflows = [];
          cx?.notify();
        }
        return;
      }
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        this.workflows = parsed;
        cx?.notify();
        for (const w of parsed.slice(0, 5)) {
          if (w?.id) await this.loadWorkflowDetail(w.id, cx);
        }
      }
    } catch {
      /* ignore */
    }
  }

  async loadWorkflowDetail(wfId, cx) {
    if (!wfId || this.busyWorkflows.has(wfId)) return;
    this.busyWorkflows.add(wfId);
    try {
      const raw = await readTextFile(`${this.workflowsDir()}/${wfId}.json`);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object") {
        this.workflowDetails.set(wfId, parsed);
        cx?.notify();
      }
    } catch {
      /* ignore */
    } finally {
      this.busyWorkflows.delete(wfId);
    }
  }

  async loadCatalog(cwd, cx) {
    if (checking() || this.catalogBusy) return;
    this.catalogBusy = true;
    this.catalogError = null;
    cx?.notify();
    try {
      const args = ["catalog", "--json"];
      if (cwd) args.push("--cwd", cwd);
      const res = await exec("hc-deck", args);
      if (res?.code === 0 && res.stdout) {
        this.catalog = JSON.parse(res.stdout);
      } else {
        this.catalogError = res?.stderr?.trim() || "hc-deck catalog failed";
      }
    } catch (err) {
      this.catalogError = String(err?.message ?? err);
    } finally {
      this.catalogBusy = false;
      cx?.notify();
    }
  }
}
