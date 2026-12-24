/* B 包：个人私信、咨询私信未读红点与已读提交。
 *
 * 规则：
 * - 首次加载、切回前台及前台每 10 秒刷新统计；普通页只查统计。
 * - 列表页刷新列表片段后填入各行未读数，零条隐藏；只看列表不标已读。
 * - 详情页首屏及后续片段成功展示后提交已读（POST read/），以返回统计更新红点。
 * - 页面隐藏时暂停更新；提交已读前再次确认仍可见。
 * - 避免请求重叠；旧响应不得覆盖新状态（epoch 校验）。
 * - 片段替换只改 #dm-list / #dm-thread 节点，不触碰刷新区外的输入框和错误提示。
 * - 失败保留原状态下次再试；401 视为登录过期，停止轮询与已读提交。
 * - 样例模式：页面提供 window.DM_BOOTSTRAP 时使用内存替身（本地测试页专用）。
 */
(() => {
  "use strict";

  const configEl = document.getElementById("dm-config");
  if (!configEl) return;

  const boot = window.DM_BOOTSTRAP || null;
  const POLL_MS = 10000;
  const link = document.getElementById("dm-link");
  const badge = document.getElementById("dm-badge");
  const listNode = document.getElementById("dm-list");
  const threadNode = document.getElementById("dm-thread");

  const state = {
    stats: { total: 0, by_conversation: {} },
    inFlight: { stats: false, list: false, thread: false, read: false },
    epoch: 0,
    timer: null,
    firstRun: true,
    stopped: false,
  };

  // ---------- 数据接口：真实接口 / 样例替身 ----------

  function realApi() {
    const csrfToken = () => {
      const input = document.querySelector("#dm-csrf input[name=csrfmiddlewaretoken]");
      return input ? input.value : "";
    };

    async function getJson(url, options) {
      const res = await fetch(url, options);
      if (res.status === 401) {
        const err = new Error("unauthorized");
        err.unauthorized = true;
        throw err;
      }
      if (!res.ok) {
        const err = new Error(`request failed: ${res.status}`);
        err.status = res.status;
        throw err;
      }
      return res.json();
    }

    async function getFragment(url) {
      // 重定向（如跳登录页）视为失败，不替换、不标已读
      const res = await fetch(url, { redirect: "error" });
      if (!res.ok) throw new Error(`fragment failed: ${res.status}`);
      const type = res.headers.get("content-type") || "";
      if (!type.includes("text/html")) throw new Error("fragment is not html");
      return res.text();
    }

    function withParam(url) {
      const base = url.split("#")[0];
      return base + (base.includes("?") ? "&" : "?") + "fragment=1";
    }

    return {
      async getUnread() {
        return getJson(configEl.dataset.unreadUrl);
      },
      async refreshList() {
        const base = configEl.dataset.listUrl;
        if (!base) throw new Error("list route not wired");
        return getFragment(withParam(base));
      },
      async refreshThread() {
        return getFragment(withParam(window.location.href));
      },
      async submitRead(conversationId, throughId) {
        const body = new URLSearchParams();
        body.set("conversation_id", conversationId);
        body.set("through_id", throughId);
        return getJson(configEl.dataset.readUrl, {
          method: "POST",
          headers: {
            "X-CSRFToken": csrfToken(),
            "Content-Type": "application/x-www-form-urlencoded",
          },
          body: body.toString(),
        });
      },
    };
  }

  function sampleApi(b) {
    const clone = (stats) => ({
      total: stats.total,
      by_conversation: { ...stats.by_conversation },
    });
    return {
      async getUnread() {
        if (b.unauthorized) {
          const err = new Error("unauthorized");
          err.unauthorized = true;
          throw err;
        }
        return clone(b.unread);
      },
      async refreshList() {
        if (b.failList) throw new Error("模拟列表刷新失败");
        return b.listHtml;
      },
      async refreshThread() {
        if (b.failThread) throw new Error("模拟详情刷新失败");
        return b.threadHtml;
      },
      async submitRead(conversationId, throughId) {
        if (b.unauthorized) {
          const err = new Error("unauthorized");
          err.unauthorized = true;
          throw err;
        }
        const next = b.onRead
          ? b.onRead(b, conversationId, throughId)
          : { total: 0, by_conversation: {} };
        b.unread = clone(next);
        return clone(next);
      },
    };
  }

  const api = boot ? sampleApi(boot) : realApi();

  // ---------- 渲染 ----------

  function visible() {
    return document.visibilityState === "visible";
  }

  function renderStats(stats) {
    state.stats = stats;
    const consultations = stats.consultations || 0;
    const total = stats.total - consultations;
    document.querySelectorAll(".consultation-badge").forEach((span) => {
      span.hidden = consultations === 0;
      span.textContent = consultations > 99 ? "99+" : String(consultations);
      span.setAttribute("aria-label", `咨询私信，${consultations} 条未读`);
    });
    if (badge) {
      badge.hidden = total === 0;
      badge.textContent = total > 99 ? "99+" : String(total);
    }
    if (link) {
      link.setAttribute("aria-label", total > 0 ? `私信，${total} 条未读` : "私信");
    }
    fillListBadges();
  }

  function fillListBadges() {
    if (!listNode) return;
    listNode.querySelectorAll("[data-dm-unread]").forEach((span) => {
      const count = state.stats.by_conversation[span.dataset.dmUnread] || 0;
      span.textContent = String(count);
      span.hidden = count === 0;
    });
  }

  function replaceFragment(node, html) {
    const holder = document.createElement("template");
    holder.innerHTML = html.trim();
    const freshRoot = holder.content.querySelector(node.id ? `#${node.id}` : null);
    if (!freshRoot) return false;
    if (node === threadNode) {
      if (freshRoot.dataset.conversationId !== node.dataset.conversationId) return false;
      if (freshRoot.dataset.throughId) {
        node.dataset.throughId = freshRoot.dataset.throughId;
      } else {
        delete node.dataset.throughId;
      }
    }
    node.innerHTML = freshRoot.innerHTML;
    return true;
  }

  // ---------- 轮询与已读 ----------

  async function refreshStats(epoch) {
    if (state.inFlight.stats) return;
    state.inFlight.stats = true;
    try {
      const stats = await api.getUnread();
      if (epoch === state.epoch && visible()) renderStats(stats);
    } catch (err) {
      if (err.unauthorized) stopAll();
    } finally {
      state.inFlight.stats = false;
    }
  }

  async function refreshList(epoch) {
    if (!listNode || state.inFlight.list) return;
    state.inFlight.list = true;
    try {
      const html = await api.refreshList();
      if (epoch !== state.epoch || !visible()) return;
      replaceFragment(listNode, html);
      fillListBadges();
    } catch {
      // 失败保留原状态，下一轮再试
    } finally {
      state.inFlight.list = false;
    }
  }

  async function refreshThread(epoch) {
    if (!threadNode || state.inFlight.thread) return;
    state.inFlight.thread = true;
    try {
      const html = await api.refreshThread();
      if (epoch !== state.epoch || !visible()) return;
      if (!replaceFragment(threadNode, html)) return;
      await submitReadIfNeeded(epoch);
    } catch {
      // 失败保留原状态，下一轮再试
    } finally {
      state.inFlight.thread = false;
    }
  }

  async function submitReadIfNeeded(epoch) {
    if (!threadNode || state.inFlight.read) return;
    const conversationId = threadNode.dataset.conversationId;
    const throughId = threadNode.dataset.throughId;
    if (!conversationId || !throughId) return;
    if (!visible()) return; // 提交已读前再次确认仍可见
    state.inFlight.read = true;
    try {
      const stats = await api.submitRead(conversationId, throughId);
      if (epoch === state.epoch && visible()) renderStats(stats);
    } catch (err) {
      if (err.unauthorized) stopAll();
    } finally {
      state.inFlight.read = false;
    }
  }

  async function tick() {
    if (!visible() || state.stopped) return;
    const epoch = ++state.epoch;
    await refreshStats(epoch);
    if (epoch !== state.epoch || state.stopped || !visible()) return;
    if (listNode) {
      await refreshList(epoch);
    } else if (threadNode) {
      if (state.firstRun) {
        // 首屏已完整展示，直接提交已读
        await submitReadIfNeeded(epoch);
      } else {
        await refreshThread(epoch);
      }
    }
    state.firstRun = false;
  }

  function startPolling() {
    if (state.stopped) return;
    tick();
    if (!state.timer) {
      state.timer = window.setInterval(tick, POLL_MS);
    }
  }

  function stopPolling() {
    if (state.timer) {
      window.clearInterval(state.timer);
      state.timer = null;
    }
  }

  function stopAll() {
    // 登录过期等：停止轮询与已读提交，保留当前展示
    stopPolling();
    state.stopped = true;
  }

  document.addEventListener("visibilitychange", () => {
    if (visible()) {
      startPolling();
    } else {
      stopPolling();
    }
  });

  if (visible()) startPolling();
})();
