(() => {
  const state = {
    query: "",
    provider: "youtube",
    results: [],
    selectedIds: new Set(),
    activeJobId: null,
    pollTimer: null,
    hideTimer: null,
    jobFinished: false,
    previewTimer: null,
    previewSessionId: 0,
    activePreviewCard: null,
    activePreviewHost: null,
    activeYtPlayer: null,
    blockedEmbedIds: new Set(),
  };

  let ytApiPromise = null;
  function loadYouTubeIframeApi() {
    if (window.YT && typeof window.YT.Player === "function") {
      return Promise.resolve(window.YT);
    }
    if (ytApiPromise) return ytApiPromise;

    ytApiPromise = new Promise((resolve, reject) => {
      const prevReady = window.onYouTubeIframeAPIReady;
      window.onYouTubeIframeAPIReady = () => {
        if (typeof prevReady === "function") prevReady();
        resolve(window.YT);
      };

      const script = document.createElement("script");
      script.src = "https://www.youtube.com/iframe_api";
      script.async = true;
      script.onerror = () => {
        ytApiPromise = null;
        reject(new Error("Failed to load YouTube IFrame API"));
      };
      document.head.appendChild(script);
    });
    return ytApiPromise;
  }

  const el = {
    pillApi: document.getElementById("pillApi"),
    pillFfmpeg: document.getElementById("pillFfmpeg"),
    pillLibrary: document.getElementById("pillLibrary"),
    searchForm: document.getElementById("searchForm"),
    queryInput: document.getElementById("queryInput"),
    providerSelect: document.getElementById("providerSelect"),
    maxResultsInput: document.getElementById("maxResultsInput"),
    targetCountInput: document.getElementById("targetCountInput"),
    searchBtn: document.getElementById("searchBtn"),
    searchBanner: document.getElementById("searchBanner"),
    controlsBar: document.getElementById("controlsBar"),
    summaryCounts: document.getElementById("summaryCounts"),
    summaryDetail: document.getElementById("summaryDetail"),
    selectTargetBtn: document.getElementById("selectTargetBtn"),
    selectNewBtn: document.getElementById("selectNewBtn"),
    clearSelectionBtn: document.getElementById("clearSelectionBtn"),
    collectionInput: document.getElementById("collectionInput"),
    authorizedCheckbox: document.getElementById("authorizedCheckbox"),
    downloadBtn: document.getElementById("downloadBtn"),
    progressPanel: document.getElementById("progressPanel"),
    progressSummary: document.getElementById("progressSummary"),
    jobStateBadge: document.getElementById("jobStateBadge"),
    closeProgressBtn: document.getElementById("closeProgressBtn"),
    overallProgressFill: document.getElementById("overallProgressFill"),
    progressItems: document.getElementById("progressItems"),
    resultsGrid: document.getElementById("resultsGrid"),
    emptyState: document.getElementById("emptyState"),
    collectionsList: document.getElementById("collectionsList"),
    refreshLibraryBtn: document.getElementById("refreshLibraryBtn"),
  };

  function hideProgressPanel() {
    if (state.hideTimer) {
      clearTimeout(state.hideTimer);
      state.hideTimer = null;
    }
    el.progressPanel.classList.add("hidden");
  }

  function showBanner(msg, type = "info") {
    el.searchBanner.textContent = msg;
    el.searchBanner.className = `banner ${type}`;
  }

  function hideBanner() {
    el.searchBanner.className = "banner hidden";
  }

  function formatViews(num) {
    if (num === null || num === undefined) return "N/A views";
    if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(1)}M views`;
    if (num >= 1_000) return `${(num / 1_000).toFixed(1)}K views`;
    return `${num} views`;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function getTargetCount() {
    const val = parseInt(el.targetCountInput.value, 10);
    return Number.isFinite(val) && val > 0 ? Math.min(val, 100) : 50;
  }

  function updateSummaryAndButtons() {
    const total = state.results.length;
    const inLib = state.results.filter((r) => r.already_in_library).length;
    const selected = state.selectedIds.size;
    const target = getTargetCount();

    el.summaryCounts.textContent = `${total} results · ${selected} / ${target} selected`;
    el.summaryDetail.textContent = inLib > 0 ? `(${inLib} already in library — will link without re-downloading)` : "";
    el.downloadBtn.disabled = selected === 0 || !el.authorizedCheckbox.checked;
  }

  function stopActivePreview() {
    state.previewSessionId += 1;
    if (state.previewTimer) {
      clearTimeout(state.previewTimer);
      state.previewTimer = null;
    }
    if (state.activePreviewCard) {
      state.activePreviewCard.classList.remove("previewing");
      state.activePreviewCard = null;
    }
    if (state.activeYtPlayer) {
      try {
        state.activeYtPlayer.stopVideo();
      } catch (_) {}
      try {
        state.activeYtPlayer.destroy();
      } catch (_) {}
      state.activeYtPlayer = null;
    }
    if (state.activePreviewHost) {
      state.activePreviewHost.remove();
      state.activePreviewHost = null;
    }
  }

  function schedulePreview(card, thumbWrap, videoId) {
    if (state.blockedEmbedIds.has(videoId)) return;
    stopActivePreview();
    const sessionId = state.previewSessionId;

    state.previewTimer = setTimeout(() => {
      state.previewTimer = null;
      if (state.previewSessionId !== sessionId) return;

      loadYouTubeIframeApi()
        .then((YT) => {
          if (state.previewSessionId !== sessionId) return;

          const host = document.createElement("div");
          host.className = "preview-frame";
          const mount = document.createElement("div");
          host.appendChild(mount);
          thumbWrap.appendChild(host);

          state.activePreviewCard = card;
          state.activePreviewHost = host;

          const player = new YT.Player(mount, {
            videoId,
            playerVars: {
              autoplay: 1,
              mute: 1,
              controls: 0,
              rel: 0,
              modestbranding: 1,
              playsinline: 1,
              iv_load_policy: 3,
              disablekb: 1,
            },
            events: {
              onReady: (ev) => {
                if (state.previewSessionId !== sessionId) {
                  try {
                    ev.target.destroy();
                  } catch (_) {}
                  return;
                }
                try {
                  ev.target.mute();
                  ev.target.playVideo();
                } catch (_) {}
                card.classList.add("previewing");
              },
              onError: () => {
                // Respect embedding restrictions / unavailable videos (codes 2, 5, 100, 101, 150).
                state.blockedEmbedIds.add(videoId);
                if (state.previewSessionId === sessionId) {
                  stopActivePreview();
                }
              },
            },
          });

          if (state.previewSessionId !== sessionId) {
            try {
              player.destroy();
            } catch (_) {}
            host.remove();
            return;
          }
          state.activeYtPlayer = player;
        })
        .catch(() => {
          if (state.previewSessionId === sessionId) {
            stopActivePreview();
          }
        });
    }, 500);
  }

  function renderResults() {
    stopActivePreview();
    el.resultsGrid.innerHTML = "";
    if (!state.results.length) {
      el.emptyState.classList.remove("hidden");
      el.controlsBar.classList.add("hidden");
      return;
    }

    el.emptyState.classList.add("hidden");
    el.controlsBar.classList.remove("hidden");

    const fragment = document.createDocumentFragment();
    for (const item of state.results) {
      const card = document.createElement("article");
      const isSelected = state.selectedIds.has(item.video_id);
      card.className = `video-card${isSelected ? " selected" : ""}`;
      card.dataset.videoId = item.video_id;

      const badgeHtml = item.already_in_library
        ? `<span class="library-badge" title="Already in: ${escapeHtml((item.existing_collections || []).join(", "))}">In Library</span>`
        : "";

      card.innerHTML = `
        <div class="thumb-wrap">
          <img src="${escapeHtml(item.thumbnail_url)}" alt="" loading="lazy" />
          <input type="checkbox" class="select-box" ${isSelected ? "checked" : ""} aria-label="Select ${escapeHtml(item.title)}" />
          <span class="duration-pill">${escapeHtml(item.duration_formatted || "0:00")}</span>
          ${badgeHtml}
        </div>
        <div class="video-body">
          <h3 class="video-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</h3>
          <div class="video-meta">
            <span>${escapeHtml(item.channel)}</span>
            <span>${escapeHtml(formatViews(item.view_count))}</span>
          </div>
          <div class="video-footer">
            <span class="muted">${escapeHtml(item.video_id)}</span>
            <a href="${escapeHtml(item.url)}" target="_blank" rel="noopener noreferrer">Open on YouTube ↗</a>
          </div>
        </div>
      `;

      const checkbox = card.querySelector(".select-box");
      const link = card.querySelector("a");

      link.addEventListener("click", (ev) => ev.stopPropagation());

      const toggle = (forceChecked) => {
        const next = forceChecked !== undefined ? forceChecked : !state.selectedIds.has(item.video_id);
        if (next) {
          state.selectedIds.add(item.video_id);
        } else {
          state.selectedIds.delete(item.video_id);
        }
        checkbox.checked = next;
        card.classList.toggle("selected", next);
        updateSummaryAndButtons();
      };

      checkbox.addEventListener("click", (ev) => {
        ev.stopPropagation();
        toggle(checkbox.checked);
      });
      card.addEventListener("click", () => toggle());

      if (item.provider === "youtube" && item.embeddable !== false) {
        const thumbWrap = card.querySelector(".thumb-wrap");
        card.addEventListener("mouseenter", () => schedulePreview(card, thumbWrap, item.video_id));
        card.addEventListener("mouseleave", () => {
          if (state.activePreviewCard === card || state.previewTimer) {
            stopActivePreview();
          }
        });
      }

      fragment.appendChild(card);
    }

    el.resultsGrid.appendChild(fragment);
    updateSummaryAndButtons();
  }

  async function fetchStatus() {
    try {
      const res = await fetch("/api/status");
      const data = await res.json();

      el.providerSelect.innerHTML = "";
      for (const p of data.providers || []) {
        const opt = document.createElement("option");
        opt.value = p.name;
        opt.textContent = p.display_name + (p.configured ? "" : " (API key missing)");
        el.providerSelect.appendChild(opt);
      }

      const activeProvider = (data.providers || []).find((p) => p.name === el.providerSelect.value) || (data.providers || [])[0];
      if (activeProvider && activeProvider.configured) {
        el.pillApi.textContent = "API: configured";
        el.pillApi.className = "pill ok";
      } else {
        el.pillApi.textContent = "API: key missing (.env)";
        el.pillApi.className = "pill warn";
      }

      if (data.ffmpeg_available && data.ffprobe_available) {
        el.pillFfmpeg.textContent = "FFmpeg: ready";
        el.pillFfmpeg.className = "pill ok";
      } else {
        el.pillFfmpeg.textContent = "FFmpeg: missing";
        el.pillFfmpeg.className = "pill warn";
      }

      el.pillLibrary.textContent = `Library: ${data.asset_count} assets · ${data.collection_count} collections`;
    } catch (err) {
      el.pillApi.textContent = "Status error";
    }
  }

  async function fetchLibrary() {
    try {
      const res = await fetch("/api/library");
      const data = await res.json();
      el.pillLibrary.textContent = `Library: ${data.total_assets} assets · ${data.collections.length} collections`;

      el.collectionsList.innerHTML = "";
      if (!data.collections.length) {
        el.collectionsList.innerHTML = `<p class="muted">No collections saved yet. Search and authorize downloads to build your first collection.</p>`;
        return;
      }

      for (const col of data.collections) {
        const div = document.createElement("div");
        div.className = "collection-card";
        div.innerHTML = `
          <strong>${escapeHtml(col.name)}</strong>
          <span class="muted">${col.video_count} video reference(s)</span>
          <code>${escapeHtml(col.slug)}</code>
        `;
        el.collectionsList.appendChild(div);
      }
    } catch (err) {
      console.error("Failed to load library", err);
    }
  }

  el.searchForm.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const query = el.queryInput.value.trim();
    if (!query) return;

    hideBanner();
    if (state.jobFinished) {
      hideProgressPanel();
    }
    el.searchBtn.disabled = true;
    el.searchBtn.textContent = "Searching…";

    try {
      const params = new URLSearchParams({
        q: query,
        provider: el.providerSelect.value,
        max_results: el.maxResultsInput.value || "100",
      });
      const res = await fetch(`/api/search?${params.toString()}`);
      const data = await res.json();

      if (!res.ok) {
        showBanner(data.error || "Search failed.", "error");
        state.results = [];
        state.selectedIds.clear();
        renderResults();
        return;
      }

      state.query = data.query;
      state.provider = data.provider;
      state.results = data.results || [];
      state.selectedIds.clear();
      el.collectionInput.value = data.query;
      renderResults();

      if (!state.results.length) {
        showBanner("No videos found for this query.", "info");
      }
    } catch (err) {
      showBanner(`Network error: ${err.message}`, "error");
    } finally {
      el.searchBtn.disabled = false;
      el.searchBtn.textContent = "Search";
    }
  });

  el.selectTargetBtn.addEventListener("click", () => {
    state.selectedIds.clear();
    const target = getTargetCount();
    for (const item of state.results.slice(0, target)) {
      state.selectedIds.add(item.video_id);
    }
    renderResults();
  });

  el.selectNewBtn.addEventListener("click", () => {
    state.selectedIds.clear();
    const target = getTargetCount();
    for (const item of state.results) {
      if (state.selectedIds.size >= target) break;
      if (!item.already_in_library) {
        state.selectedIds.add(item.video_id);
      }
    }
    renderResults();
  });

  el.clearSelectionBtn.addEventListener("click", () => {
    state.selectedIds.clear();
    renderResults();
  });

  el.targetCountInput.addEventListener("change", updateSummaryAndButtons);
  el.authorizedCheckbox.addEventListener("change", updateSummaryAndButtons);
  el.refreshLibraryBtn.addEventListener("click", fetchLibrary);
  el.closeProgressBtn.addEventListener("click", hideProgressPanel);

  function renderJob(job) {
    el.progressPanel.classList.remove("hidden");
    el.jobStateBadge.textContent = job.status;
    el.jobStateBadge.className = `badge ${job.status}`;
    el.overallProgressFill.style.width = `${job.overall_percent || 0}%`;

    el.progressSummary.textContent =
      `${job.completed} / ${job.total} processed · ` +
      `${job.downloaded} downloaded · ${job.linked} linked (no duplicate) · ${job.failed} failed`;

    el.progressItems.innerHTML = "";
    for (const item of job.items || []) {
      const row = document.createElement("div");
      row.className = "progress-row";
      const detail =
        item.status === "downloading"
          ? `${Math.round(item.percent || 0)}% ${item.speed ? "· " + item.speed : ""} ${item.eta ? "· ETA " + item.eta : ""}`
          : `${Math.round(item.percent || 0)}%`;
      row.innerHTML = `
        <span class="row-title" title="${escapeHtml(item.title)}">${escapeHtml(item.title)}</span>
        <span class="badge ${escapeHtml(item.status)}">${escapeHtml(item.status)}</span>
        <span class="muted" style="text-align:right">${escapeHtml(detail)}</span>
        ${item.error ? `<div class="row-error">${escapeHtml(item.error)}</div>` : ""}
      `;
      el.progressItems.appendChild(row);
    }
  }

  async function pollJob(jobId) {
    try {
      const res = await fetch(`/api/jobs/${encodeURIComponent(jobId)}`);
      if (!res.ok) return;
      const job = await res.json();
      renderJob(job);

      if (job.status === "completed" || job.status === "failed") {
        clearInterval(state.pollTimer);
        state.pollTimer = null;
        state.jobFinished = true;
        fetchLibrary();
        fetchStatus();

        if (job.status === "completed" && !job.failed) {
          showBanner(
            `Download complete: ${job.downloaded} downloaded, ${job.linked} linked (no duplicate), 0 failed.`,
            "info"
          );
          if (state.hideTimer) clearTimeout(state.hideTimer);
          state.hideTimer = setTimeout(() => {
            hideProgressPanel();
          }, 2500);
        }
      }
    } catch (err) {
      console.error("Polling error", err);
    }
  }

  el.downloadBtn.addEventListener("click", async () => {
    const selectedVideos = state.results.filter((r) => state.selectedIds.has(r.video_id));
    if (!selectedVideos.length) return;
    if (!el.authorizedCheckbox.checked) {
      showBanner("Please confirm authorization before downloading.", "error");
      return;
    }

    hideBanner();
    el.downloadBtn.disabled = true;

    try {
      const res = await fetch("/api/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          query: state.query,
          collection_name: el.collectionInput.value.trim() || state.query,
          authorized: true,
          videos: selectedVideos,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        showBanner(data.error || "Could not start download job.", "error");
        updateSummaryAndButtons();
        return;
      }

      state.activeJobId = data.job_id;
      state.jobFinished = false;
      if (state.hideTimer) {
        clearTimeout(state.hideTimer);
        state.hideTimer = null;
      }
      if (state.pollTimer) clearInterval(state.pollTimer);
      await pollJob(data.job_id);
      state.pollTimer = setInterval(() => pollJob(data.job_id), 600);
    } catch (err) {
      showBanner(`Network error: ${err.message}`, "error");
    } finally {
      updateSummaryAndButtons();
    }
  });

  fetchStatus();
  fetchLibrary();
})();
