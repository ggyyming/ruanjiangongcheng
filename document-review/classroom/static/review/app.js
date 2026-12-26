// 所有表单均可在不启用脚本时提交。
const reveal = document.querySelector("[data-password]");
if (reveal) {
    reveal.hidden = false;
    reveal.addEventListener("click", () => {
        const input = document.getElementById("id_password");
        const show = input.type === "password";
        input.type = show ? "text" : "password";
        reveal.setAttribute("aria-pressed", String(show));
        reveal.setAttribute("aria-label", show ? "隐藏密码" : "显示密码");
    });
}

const copy = document.querySelector("[data-copy]");
if (copy && navigator.clipboard) {
    copy.hidden = false;
    copy.addEventListener("click", async () => {
        try {
            await navigator.clipboard.writeText(document.getElementById("invite").textContent);
            copy.textContent = "已复制";
        } catch {
            copy.textContent = "请手动复制";
        }
        setTimeout(() => { copy.textContent = "复制邀请码"; }, 2200);
    });
}

const file = document.querySelector("#id_file");
if (file) {
    file.addEventListener("change", () => {
        const selected = file.files[0];
        const label = document.getElementById("file-name");
        label.textContent = selected ? selected.name : "点击选择文件，或拖放至此";
        file.setCustomValidity(selected && selected.size > 20 * 1024 * 1024 ? "文件不能超过 20 MiB" : "");
    });
}

// 窄屏按记录纵向展示，字段名复用表头。没有脚本时保留可横向滚动的表格。
for (const table of document.querySelectorAll(".table-scroll table")) {
    if (!table.tHead || table.tHead.rows[0].cells.length < 4) continue;
    const headings = Array.from(table.tHead.rows[0].cells, cell => cell.textContent);
    for (const row of table.tBodies[0].rows) {
        for (const cell of row.cells) {
            if (cell.colSpan === 1) cell.dataset.label = headings[cell.cellIndex];
        }
    }
    table.classList.add("mobile-list");
}

const reader = document.querySelector(".review-layout");
const chapter = document.getElementById("reader-index");
const expand = document.getElementById("expand-reader");
function setReadingMode(full) {
    reader.classList.toggle("reading-only", full);
    expand.textContent = full ? "查看疑点" : "专注阅读";
    expand.setAttribute("aria-pressed", String(full));
}
if (expand) {
    expand.hidden = false;
    setReadingMode(reader.classList.contains("reading-only"));
    expand.addEventListener("click", () => setReadingMode(!reader.classList.contains("reading-only")));
}
if (chapter) {
    chapter.hidden = false;
    chapter.addEventListener("change", () => {
        const target = document.getElementById("source-" + chapter.value);
        if (!target) return;
        reader.querySelectorAll(".selected").forEach(el => el.classList.remove("selected"));
        target.classList.add("selected");
        const pane = target.parentElement;
        pane.scrollTop += target.getBoundingClientRect().top - pane.getBoundingClientRect().top - 12;
        chapter.value = "";
    });
}

// 原文与候选互相定位。链接仍可在禁用脚本时跳转。
const filters = document.querySelector(".filters");
if (filters) {
    const cards = Array.from(document.querySelectorAll(".issue"));
    const controls = Array.from(filters.querySelectorAll("select"));
    const source = document.querySelector(".source-scroll");
    filters.hidden = false;
    function focusEvidence(link, jump) {
        document.querySelectorAll(".review-layout .selected").forEach(el => el.classList.remove("selected"));
        if (!link) return;
        const target = document.getElementById("source-" + link.dataset.ref);
        if (!target) return;
        target.classList.add("selected");
        link.classList.add("selected");
        link.closest(".issue").classList.add("selected");
        source.scrollTop += target.getBoundingClientRect().top - source.getBoundingClientRect().top - source.clientHeight / 3;
        if (jump && (source.getBoundingClientRect().bottom < 0 || source.getBoundingClientRect().top > innerHeight || matchMedia("(max-width:790px)").matches)) {
            target.scrollIntoView({block:"center"});
        }
    }
    function filterCards() {
        let count = 0;
        for (const card of cards) {
            card.hidden = controls.some(c => c.value && c.value !== card.dataset[c.dataset.filter]);
            if (!card.hidden) count++;
        }
        document.getElementById("visible-count").textContent = count + " 组";
        document.getElementById("no-match").hidden = count > 0;
        reader.querySelectorAll(".selected").forEach(el => el.classList.remove("selected"));
    }
    for (const link of document.querySelectorAll("[data-ref]")) {
        const target = document.getElementById("source-" + link.dataset.ref);
        if (!target) continue;
        const card = link.closest(".issue");
        target.classList.add("linked");
        const back = document.createElement("a");
        back.href = "#" + card.id;
        back.textContent = "疑点 " + (cards.indexOf(card) + 1);
        back.title = card.querySelector("h2").textContent;
        target.querySelector("small").append(back);
        back.addEventListener("click", () => {
            setReadingMode(false);
            if (card.hidden) {
                controls.forEach(c => c.value = "");
                filterCards();
            }
            focusEvidence(link, false);
        });
        link.addEventListener("click", event => {
            event.preventDefault();
            focusEvidence(link, true);
        });
    }
    filters.addEventListener("change", filterCards);
    filterCards();
}
