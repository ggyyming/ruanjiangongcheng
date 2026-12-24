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

const search = document.querySelector("[data-filter]");
if (search) {
    search.closest("label").hidden = false;
    const sections = document.querySelectorAll("[data-section]");
    search.addEventListener("input", () => {
        let total = 0;
        const term = search.value.trim().toLowerCase();
        for (const section of sections) {
            let matches = 0;
            for (const item of section.querySelectorAll("[data-item]")) {
                item.hidden = !item.textContent.toLowerCase().includes(term);
                if (!item.hidden) matches++;
            }
            section.hidden = matches === 0;
            total += matches;
        }
        document.getElementById("no-matches").hidden = total > 0;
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
