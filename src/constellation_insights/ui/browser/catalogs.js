// Tabular observations, paging and selected-record details.
function workspaceCatalogs({ Component, esc, text, count, within, onPick }) {
  function tableCount({ first, size, total, all, filtered }) {
    const paged = total > size;
    const shown = total ? `${count(first + 1)} to ${count(Math.min(first + size, total))} of ${count(total)}` : "No rows";
    const kept = filtered ? `${count(total)} of ${count(all)} in the filtered range` : "";
    return [kept, paged || !total ? shown : ""].filter(Boolean).join(" · ");
  }

  class Table extends Component {
    draw() {
      const { columns, rows } = this.view;
      this.numeric = columns.map((_, i) => rows.some((r) => r[i] !== null) && rows.every((r) => r[i] === null || typeof r[i] === "number"));
      const head = columns.map((c, i) => `<th scope="col"${this.numeric[i] ? ' class="number"' : ""}>${esc(c)}</th>`);
      this.content(`<p class="note" role="status" hidden></p>
        <div class="scroll"><table role="grid"><thead><tr>${head.join("")}</tr></thead><tbody></tbody></table></div>
        <div class="bar" hidden><span class="note count grow"></span>
          <button class="previous">Previous</button><button class="next">Next</button></div>`);
      onPick(this.$("tbody"), "tr[data-id]", (id) => this.pick(id));
      this.$(".previous").onclick = () => this.turn(this.page - 1);
      this.$(".next").onclick = () => this.turn(this.page + 1);
      this.page = 0;
      this.listed = this.turned = undefined;
    }
    show(s) {
      super.show(s);
      this.state = s;
      const { ids, filter, times, page } = this.view;
      const range = filter ? this.store.range(filter.name) : null;
      this.rows = ids.map((_, i) => i).filter((i) => !filter || within(times[i], range));
      const at = s.status === "selected" ? this.rows.findIndex((i) => ids[i] === s.id) : -1;
      // Follow a new selection or filter. Otherwise leave the reader on their page.
      const change = `${s.id} ${range}`;
      if (change !== this.turned) {
        if (at >= 0) this.page = page === null ? 0 : Math.floor(at / page);
        this.turned = change;
      }
      const hidden = s.status === "selected" && at < 0 && ids.includes(s.id);
      const note = this.missing(s) || (hidden ? `The selected ${s.name} is outside the filtered range.` : "");
      this.$(".note").textContent = note;
      this.$(".note").hidden = !note;
      this.range = range;
      this.turn(this.page);
    }
    turn(page) {
      const { ids, rows, page: limit } = this.view, total = this.rows.length;
      const size = limit ?? Math.max(1, total);
      const last = Math.max(0, Math.ceil(total / size) - 1);
      this.page = Math.max(0, Math.min(page, last));
      const first = this.page * size, listed = `${first} ${this.range}`;
      // Rebuilding rows would take the focus from the row that was just selected.
      if (listed !== this.listed) {
        this.$("tbody").innerHTML = this.rows.slice(first, first + size).map((i) =>
          `<tr tabindex="0" data-id="${esc(ids[i])}">${rows[i].map((v, c) =>
            `<td${this.numeric[c] ? ' class="number"' : ""}>${esc(text(v))}</td>`).join("")}</tr>`).join("");
        this.$(".scroll").scrollTop = 0;
        this.listed = listed;
      }
      for (const r of this.shadowRoot.querySelectorAll("tr[data-id]")) {
        const selected = this.state.status === "selected" && r.dataset.id === this.state.id;
        if (selected && r.ariaSelected !== "true") reveal(this.$(".scroll"), r);
        r.ariaSelected = String(selected);
      }
      this.$(".count").textContent = tableCount({ first, size, total, all: ids.length, filtered: !!this.range });
      this.$(".bar").hidden = !last && !this.range && total > 0;
      this.$(".previous").hidden = this.$(".next").hidden = !last;
      this.$(".previous").disabled = this.page === 0;
      this.$(".next").disabled = this.page === last;
    }
  }

  // Scroll the table alone. The page stays where the reader left it.
  function reveal(box, row) {
    const top = row.offsetTop - row.parentNode.previousElementSibling.offsetHeight;
    if (top < box.scrollTop || row.offsetTop + row.offsetHeight > box.scrollTop + box.clientHeight)
      box.scrollTop = row.offsetTop - box.clientHeight / 2;
  }

  class Details extends Component {
    draw() {
      this.content('<div aria-live="polite"></div>');
      this.html = undefined;
    }
    show(s) {
      super.show(s);
      const { fields, rows, presentation } = this.view, row = rows[s.id];
      const article = /^[aeiou]/i.test(s.name) ? "an" : "a";
      let html = `<p class="note">Select ${article} ${esc(s.name)}.</p>`;
      if (this.missing(s)) html = `<p class="note">${esc(this.missing(s))}</p>`;
      else if (s.status === "selected") {
        const facts = (names) => `<dl>${names.map(f => `<div><dt>${esc(f)}</dt><dd>${esc(text(row[fields.indexOf(f)]))}</dd></div>`).join("")}</dl>`;
        if (!row) html = `<p class="note">No details for ${esc(s.name)} ${esc(s.id)}.</p>`;
        else if (!presentation) html = `<dl>${fields.map((f, i) => `<dt>${esc(f)}</dt><dd>${esc(text(row[i]))}</dd>`).join("")}</dl>`;
        else {
          const value = name => name && row[fields.indexOf(name)];
          const heading = (name, tag, cls) => value(name) == null ? "" : `<${tag} class="${cls}">${esc(text(value(name)))}</${tag}>`;
          const compact = presentation.layout === "compact", summary = heading(presentation.summary, "p", "record-summary");
          html = `<article class="record-card${compact ? " record-compact" : ""}"><header>${heading(presentation.title, "h3", "record-title")}${compact ? summary : ""}${heading(presentation.subtitle, "p", "record-subtitle")}</header>
            ${compact ? "" : summary}${facts(presentation.columns)}
            ${presentation.secondary.length ? `<details class="record-secondary"><summary>Report details</summary>${facts(presentation.secondary)}</details>` : ""}</article>`;
        }
      }
      const box = this.$("[aria-live]");
      if (html !== this.html) box.innerHTML = this.html = html;
    }
  }
  return { tableCount, tags: { table: Table, details: Details } };
}
