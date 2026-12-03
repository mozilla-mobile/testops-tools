(() => {
  "use strict";

  const { model, profiles, baselineProfiles = {} } = JSON.parse(document.getElementById("manager-data").textContent);
  const profilesByKey = new Map([...Object.entries(profiles), ...Object.entries(baselineProfiles)]
    .map(([id, profile]) => [profile.key, { id, profile }]));
  const editor = document.getElementById("manager-export");
  const scope = editor ? "scorecard" : "stack";
  const prefix = "engineering-review-manager-v1";
  const scenarios = new Map();
  const levels = Object.keys(model.anchors);
  const forms = Array.from(document.querySelectorAll(".manager-form"));

  function gradeEntry(entry, allowed) {
    return allowed.includes(entry?.grade) && typeof entry.reason === "string" && entry.reason.trim()
      ? { grade: entry.grade, reason: entry.reason.trim() }
      : null;
  }

  function readScenario(data) {
    if (data?.version !== 1 || !Object.hasOwn(profiles, data.subject)) {
      throw new Error("This file does not match a profile in this report.");
    }
    const entry = profilesByKey.get(data.key);
    if (entry?.id !== data.subject) {
      throw new Error("The evidence grades, review period or rubric have changed.");
    }
    const { profile } = entry;
    if (!data.overrides || typeof data.overrides !== "object" || Array.isArray(data.overrides)) {
      throw new Error("Category overrides must be an object.");
    }
    const overrides = Object.fromEntries(Object.entries(data.overrides).map(([category, entry]) => {
      const checked = gradeEntry(entry, Object.hasOwn(profile.allowed, category) ? profile.allowed[category] : []);
      if (!checked || checked.grade === profile.grades[category]) {
        throw new Error("Each override needs a different, valid category grade and a justification.");
      }
      return [category, checked];
    }));
    const defaultEntry = gradeEntry(data.default, levels);
    if (data.default != null && !defaultEntry) {
      throw new Error("The default needs a valid grade and a justification.");
    }
    return { version: 1, subject: data.subject, key: profile.key, overrides, default: defaultEntry };
  }

  function storeScenario(scenario) {
    scenarios.set(scenario.key, scenario);
    try {
      localStorage.setItem(storageKey(scenario.key), JSON.stringify(scenario));
      return true;
    } catch {
      return false;
    }
  }

  const storageKey = key => `${prefix}:${scope}:${key}`;
  for (const key of profilesByKey.keys()) {
    try {
      const saved = localStorage.getItem(storageKey(key));
      if (saved) {
        const scenario = readScenario(JSON.parse(saved));
        if (scenario.key === key) scenarios.set(key, scenario);
      }
    } catch {
      // The portable file remains available when browser storage is blocked or stale.
    }
  }

  function effectiveGrade(profile, scenario, category) {
    if (Object.hasOwn(scenario.overrides, category)) {
      return { ...scenario.overrides[category], kind: "Manager grade" };
    }
    if (!profile.grades[category] && profile.allowed[category].includes(scenario.default?.grade)) {
      return { ...scenario.default, kind: "Manager default" };
    }
    return null;
  }

  function weightedScenario(profile, scenario, weights) {
    let points = 0;
    let coverage = 0;
    let managerWeight = 0;
    for (const [category, weight] of Object.entries(weights)) {
      const manager = effectiveGrade(profile, scenario, category);
      const grade = manager?.grade ?? profile.grades[category];
      if (!grade) continue;
      points += weight * model.anchors[grade];
      coverage += weight;
      if (manager) managerWeight += weight;
    }
    if (!managerWeight) return "—";
    const score = Math.floor((2 * points + coverage) / (2 * coverage));
    return `${score} · ${managerWeight}% of weight uses manager grades`;
  }

  function render() {
    for (const node of document.querySelectorAll("[data-manager-subject]")) {
      const id = node.dataset.managerSubject;
      const baseline = node.closest("[data-review-window]")?.dataset.reviewWindow === "baseline";
      const profile = (baseline ? baselineProfiles : profiles)[id];
      const scenario = scenarios.get(profile.key);
      node.textContent = "—";
      if (!scenario) continue;
      const category = node.dataset.managerCategoryScore;
      if (category) {
        const entry = effectiveGrade(profile, scenario, category);
        if (entry) node.textContent = `${model.anchors[entry.grade]} · ${entry.grade} · ${entry.kind}`;
      } else {
        node.textContent = weightedScenario(profile, scenario, model.profiles[node.dataset.managerWeight]);
      }
    }
    if (editor) {
      const [profile] = Object.values(profiles);
      const scenario = scenarios.get(profile.key);
      for (const label of document.querySelectorAll("[data-manager-category-label]")) {
        const entry = scenario && effectiveGrade(profile, scenario, label.dataset.managerCategoryLabel);
        label.textContent = entry ? `${entry.kind} · ${entry.grade}` : "Add manager grade";
      }
    }
  }

  if (editor) {
    const [id, profile] = Object.entries(profiles)[0];
    const current = () => scenarios.get(profile.key) ?? {
      version: 1, subject: id, key: profile.key, overrides: {}, default: null,
    };
    for (const form of forms) {
      const category = form.dataset.managerCategory;
      const { grade, reason } = form.elements;
      const status = form.querySelector("[data-manager-status]");
      const scenario = current();
      const entry = category ? scenario.overrides[category] : scenario.default;
      grade.value = entry?.grade ?? "";
      reason.value = entry?.reason ?? "";
      form.addEventListener("submit", event => {
        event.preventDefault();
        const active = grade.value && (!category || grade.value !== profile.grades[category]);
        const change = active ? gradeEntry({ grade: grade.value, reason: reason.value },
          category ? profile.allowed[category] : levels) : null;
        if (active && !change) {
          status.textContent = "Enter a justification before saving.";
          reason.focus();
          return;
        }
        const next = current();
        if (category) {
          if (change) next.overrides = { ...next.overrides, [category]: change };
          else delete next.overrides[category];
        } else {
          next.default = change;
        }
        grade.value = change?.grade ?? "";
        reason.value = change?.reason ?? "";
        status.textContent = storeScenario(next)
          ? (change ? "Saved." : "Override cleared.")
          : "Updated for this tab. Download the scenario to keep it.";
        render();
      });
    }
    editor.addEventListener("click", () => {
      const url = URL.createObjectURL(new Blob([JSON.stringify(current(), null, 2) + "\n"],
        { type: "application/json" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = `manager-scenario-${id.replace(/[^a-zA-Z0-9_-]/g, "_")}.json`;
      link.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
      document.getElementById("manager-export-status").textContent = "Import this file in the weighted stack.";
    });
  } else {
    const input = document.getElementById("manager-import");
    const status = document.getElementById("manager-import-status");
    input.addEventListener("change", async () => {
      const messages = [];
      const files = Array.from(input.files);
      input.value = "";
      input.disabled = true;
      for (const [index, file] of files.entries()) {
        let data;
        try {
          data = JSON.parse(await file.text());
        } catch {
          messages.push(`File ${index + 1}: could not read the scenario JSON.`);
          continue;
        }
        try {
          const scenario = readScenario(data);
          const saved = storeScenario(scenario);
          messages.push(`File ${index + 1}: scenario loaded.${saved ? "" : " Changes last for this tab."}`);
        } catch (error) {
          messages.push(`File ${index + 1}: ${error.message}`);
        }
      }
      input.disabled = false;
      status.textContent = messages.join(" ");
      render();
    });
    document.getElementById("manager-clear").addEventListener("click", () => {
      for (const key of profilesByKey.keys()) {
        try {
          localStorage.removeItem(storageKey(key));
        } catch {
          // The in-memory scenario is cleared even without browser storage.
        }
      }
      scenarios.clear();
      status.textContent = "Cleared scenarios from this stack.";
      render();
    });
  }
  render();
})();
