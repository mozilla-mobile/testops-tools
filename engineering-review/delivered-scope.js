(() => {
  const data = JSON.parse(document.getElementById("delivered-scope-data").textContent);
  const { weights, weightedAnchors, scopeAnchors, scopeLabels } = data;
  const anonymous = document.getElementById("anonymous-stack");
  const signed = (value) => value > 0 ? `+${value}` : String(value).replace("-", "−");
  const points = (value) => signed(Number(value.toFixed(2)));
  const displayName = (person) => anonymous.checked ? person.alias : person.name;

  function appendEvidence(container, item, records) {
    const notes = [item.rationale, item.text, item.limit, item.gap].filter(Boolean);
    for (const note of notes) {
      const paragraph = document.createElement("p");
      paragraph.textContent = note;
      container.append(paragraph);
    }
    const sources = (item.evidence ?? []).map((id) => records[id])
      .filter((record) => record && /^https?:\/\//i.test(record.url));
    if (sources.length) {
      const paragraph = document.createElement("p");
      for (const [index, record] of sources.entries()) {
        const link = document.createElement("a");
        link.href = record.url;
        link.textContent = record.title;
        if (index) paragraph.append(" · ");
        paragraph.append(link);
      }
      container.append(paragraph);
    }
  }

  function showOverall(container, engineers) {
    container.replaceChildren();
    for (const person of new Set(engineers)) {
      const detail = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = `${person.name} · ${person.overall.grade ?? "Ungraded"} evidence`;
      detail.append(summary);
      appendEvidence(detail, person.overall, person.records);
      for (const [key, item] of Object.entries(person.scope_review)) {
        const heading = document.createElement("h3");
        heading.textContent = scopeLabels[key];
        detail.append(heading);
        appendEvidence(detail, item, person.records);
      }
      if (person.team_delivery) {
        const heading = document.createElement("h3");
        const { start, end } = person.team_period;
        heading.textContent = `Team delivery · ${start} to ${end}`;
        detail.append(heading);
        for (const trace of person.team_delivery) {
          const group = document.createElement("details");
          const title = document.createElement("summary");
          title.textContent = trace.title;
          group.append(title);
          for (const team of trace.teams) {
            const label = document.createElement("h4");
            label.textContent = `${team.team} · ${team.role}` + (team.state ? ` · ${team.state}` : "");
            group.append(label);
            appendEvidence(group, { ...team, text: `${team.actor}. ${team.text}` }, person.records);
            if (team.direction) {
              const { lead, credit, text } = team.direction;
              appendEvidence(group, { ...team.direction, text: `${lead} · ${credit}. ${text}` }, person.records);
            }
            if (team.required_work) {
              appendEvidence(group, { ...team.required_work, text: `Required work. ${team.required_work.text}` },
                person.records);
            }
          }
          if (trace.gap) appendEvidence(group, { gap: trace.gap }, person.records);
          detail.append(group);
        }
      }
      container.append(detail);
    }
  }

  function gapTable(container, engineers, commonWeight) {
    const scroll = document.createElement("div");
    scroll.className = "scroll";
    scroll.tabIndex = 0;
    scroll.setAttribute("role", "region");
    scroll.setAttribute("aria-label", "Category contributions to the score gap");
    const table = document.createElement("table");
    const caption = table.createCaption();
    caption.textContent = `Before rounding · ${commonWeight}% graded weight in common`;
    const heading = table.createTHead().insertRow();
    for (const label of ["Category", ...engineers.map(displayName), "Weighted gap", "Scope gap"]) {
      const cell = document.createElement("th");
      cell.scope = "col";
      cell.textContent = label;
      heading.append(cell);
    }
    scroll.append(table);
    container.append(scroll);
    return table.createTBody();
  }

  function gapRow(body, label, grades, values) {
    const row = body.insertRow();
    const heading = document.createElement("th");
    heading.scope = "row";
    heading.textContent = label;
    row.append(heading);
    const cells = grades.map((grade) => {
      const cell = row.insertCell();
      cell.textContent = grade;
      return cell;
    });
    for (const value of values) row.insertCell().textContent = points(value);
    return cells;
  }

  function showDrivers(container, engineers, profileWeights, scopeRows) {
    container.replaceChildren();
    const [left, right] = engineers;
    const graded = Object.entries(profileWeights).filter(([, weight]) => weight > 0);
    const shared = graded.filter(([name]) => left.categories[name]?.grade && right.categories[name]?.grade);
    const commonWeight = shared.reduce((total, [, weight]) => total + weight, 0);
    if (!commonWeight) {
      container.textContent = "A category gap breakdown requires shared graded evidence.";
      return;
    }
    const scales = [weightedAnchors, scopeAnchors];
    const differences = shared.map(([name, weight]) => {
      const items = engineers.map((person) => person.categories[name]);
      const [first, second] = items.map(({ grade }) => grade);
      const gaps = scales.map((anchors) => weight * (anchors[second] - anchors[first]) / commonWeight);
      return { name, items, gaps };
    }).filter(({ gaps }) => gaps.some((gap) => gap !== 0))
      .sort((first, second) => Math.abs(second.gaps[1]) - Math.abs(first.gaps[1]));
    const body = gapTable(container, engineers, commonWeight);
    for (const { name, items, gaps } of differences) {
      const cells = gapRow(body, name, items.map(({ grade }) => grade), gaps);
      for (const [index, item] of items.entries()) {
        const detail = document.createElement("details");
        detail.setAttribute("data-stack-name", "");
        const summary = document.createElement("summary");
        summary.textContent = "Evidence";
        detail.append(summary);
        appendEvidence(detail, item, engineers[index].records);
        if (detail.children.length > 1) cells[index].append(detail);
      }
    }
    const [firstCoverage, secondCoverage] = scopeRows.map(({ coverage }) => coverage);
    if (firstCoverage !== commonWeight || secondCoverage !== commonWeight) {
      const coverageGaps = scales.map((anchors, scale) => {
        const averages = engineers.map((person, index) =>
          graded.reduce((total, [name, weight]) =>
            total + weight * (anchors[person.categories[name]?.grade] ?? 0), 0) / scopeRows[index].coverage);
        return averages[1] - averages[0] - differences.reduce((total, row) => total + row.gaps[scale], 0);
      });
      gapRow(body, "Different graded categories", ["—", "—"], coverageGaps);
    }
    if (!body.rows.length) gapRow(body, "Matching category grades", ["—", "—"], [0, 0]);
  }

  for (const panel of document.querySelectorAll("[data-scope-profile]")) {
    const baseline = panel.closest("[data-review-window]")?.dataset.reviewWindow === "baseline";
    const { people, weighted, scope } = baseline ? data.baseline : data;
    const profile = panel.dataset.scopeProfile;
    const rows = scope[profile];
    const byId = new Map(rows.map((row) => [row.subject.id, row]));
    const oldScores = new Map(weighted[profile].map((row) => [row.subject.id, row.score]));
    const first = panel.querySelector("[data-scope-first]");
    const second = panel.querySelector("[data-scope-second]");
    const gap = panel.querySelector("[data-scope-gap]");
    const overall = panel.querySelector("[data-scope-overall]");
    const drivers = panel.querySelector("[data-scope-drivers]");
    const eligible = rows.filter(({ rankable }) => rankable);
    const scored = rows.filter(({ score }) => score !== null);
    for (const { subject } of rows) {
      first.add(new Option(people[subject.id].name, subject.id));
      second.add(new Option(people[subject.id].name, subject.id));
    }
    first.value = (eligible.at(-1) ?? scored.at(-1) ?? rows[0]).subject.id;
    second.value = (eligible[0] ?? scored[0] ?? rows[0]).subject.id;

    function update() {
      const ids = [first.value, second.value];
      const engineers = ids.map((id) => people[id]);
      const scopeRows = ids.map((id) => byId.get(id));
      showOverall(overall, engineers);
      if (scopeRows.some(({ score }) => score === null)) {
        gap.textContent = "A score gap requires graded evidence for both engineers.";
        drivers.replaceChildren();
        return;
      }
      const [left, right] = scopeRows;
      gap.textContent = `${signed(oldScores.get(ids[1]) - oldScores.get(ids[0]))} weighted points → ` +
        `${signed(right.score - left.score)} scope points (second minus first)` +
        (scopeRows.some(({ rankable }) => !rankable) ? " · Low evidence coverage" : "");
      showDrivers(drivers, engineers, weights[profile], scopeRows);
    }

    function updateNames() {
      for (const option of [...first.options, ...second.options]) {
        option.textContent = displayName(people[option.value]);
      }
      update();
    }
    first.addEventListener("change", update);
    second.addEventListener("change", update);
    anonymous.addEventListener("change", updateNames);
    updateNames();
  }
})();
