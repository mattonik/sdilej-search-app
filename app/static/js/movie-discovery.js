import { esc, truncateText } from "./dom-utils.js";

export const initMovieDiscovery = ({
  elements,
  api,
  openQueueDialog,
  openTvSearch,
}) => {
  const {
    movieDiscoveryForm,
    movieDiscoveryMode,
    movieDiscoveryWindow,
    movieDiscoveryGenre,
    movieDiscoveryYear,
    movieDiscoveryLimit,
    movieDiscoveryStatus,
    movieDiscoveryResults,
    movieDiscoverySourceBtn,
    sdilejPopularSourceBtn,
    archiveSourceBtn,
    movieDiscoverySourcePanel,
    sdilejPopularSourcePanel,
    archiveSourcePanel,
    archiveSearchForm,
    archiveSearchQuery,
    archiveMediaType,
    archiveSearchStatus,
    archiveSearchResults,
    sdilejPopularFilter,
    sdilejPopularType,
    sdilejPopularSort,
    sdilejPopularRefreshBtn,
    sdilejPopularStatus,
    sdilejPopularResults,
  } = elements;

  if (!movieDiscoveryForm || !movieDiscoveryResults) {
    return {};
  }

  let genresLoaded = false;
  let popularItems = [];
  let popularLoaded = false;

  const setArchiveStatus = (message, mode = "neutral") => {
    if (!archiveSearchStatus) return;
    archiveSearchStatus.textContent = message || "";
    archiveSearchStatus.dataset.mode = mode;
  };

  const renderArchiveResults = (items) => {
    if (!archiveSearchResults) return;
    if (!items.length) {
      archiveSearchResults.innerHTML = `<div class="download-empty">No explicitly licensed media found for this search.</div>`;
      return;
    }
    archiveSearchResults.innerHTML = items.map((item) => `
      <article class="movie-discovery-card archive-discovery-card">
        <div class="movie-discovery-poster-fallback">Legal<br />media</div>
        <div class="movie-discovery-body">
          <div class="movie-discovery-head"><strong>${esc(item.title || "Untitled item")}</strong><span>${esc(item.year || "n/a")}</span></div>
          <div class="movie-discovery-meta">
            ${item.creator ? `<span>${esc(item.creator)}</span>` : ""}
            <span>${esc(item.media_type === "audio" ? "Audio" : "Video")}</span>
            <span>${esc(Number(item.downloads || 0).toLocaleString())} downloads</span>
          </div>
          ${item.description ? `<p>${esc(truncateText(item.description, 180))}</p>` : ""}
          <a href="${esc(item.item_url || "#")}" target="_blank" rel="noreferrer">View on Internet Archive</a>
          <div class="movie-discovery-actions">
            <button type="button" class="archive-queue btn btn-primary btn-sm" data-identifier="${esc(item.identifier || "")}" data-media-type="${esc(item.media_type || "movies")}">Choose file and add to queue</button>
          </div>
        </div>
      </article>
    `).join("");

    archiveSearchResults.querySelectorAll(".archive-queue").forEach((button) => {
      button.addEventListener("click", async () => {
        button.disabled = true;
        const originalLabel = button.textContent;
        button.textContent = "Checking license...";
        const mediaType = button.dataset.mediaType || "movies";
        const { ok, data } = await api.resolveInternetArchiveItem({
          identifier: button.dataset.identifier || "",
          media_type: mediaType,
        });
        if (!ok) {
          setArchiveStatus(data?.error || "This Archive item cannot be queued.", "error");
          button.textContent = originalLabel;
          button.disabled = false;
          return;
        }
        await openQueueDialog({
          intent: "enqueue",
          detailUrl: data.detail_url,
          title: data.title || "Internet Archive download",
          sourceType: "archive",
          sourceMetadata: {
            identifier: data.identifier,
            filename: data.filename,
            media_type: data.media_type,
            license_url: data.license_url,
          },
          preferredMode: "auto",
          destinationPreset: mediaType === "audio" ? "music" : "movies",
          mediaKind: mediaType === "audio" ? "music" : "movie",
          isKids: false,
        });
        button.textContent = originalLabel;
        button.disabled = false;
      });
    });
  };

  const setStatus = (message, mode = "neutral") => {
    if (!movieDiscoveryStatus) return;
    movieDiscoveryStatus.textContent = message || "";
    movieDiscoveryStatus.dataset.mode = mode;
  };

  const availabilityLabel = (status) => {
    if (status === "available") return "Available";
    if (status === "weak_match") return "Weak match";
    if (status === "error") return "Check failed";
    return "Not found";
  };

  const movieTitle = (item) => item?.title || item?.original_title || "Untitled movie";
  const movieYear = (item) => item?.year || "n/a";
  const movieVoteAverage = (item) => item?.vote_average ?? "n/a";
  const movieVoteCount = (item) => item?.vote_count ?? 0;
  const movieLanguages = (best) => (Array.isArray(best?.detected_languages) ? best.detected_languages : []);

  const setPopularStatus = (message, mode = "neutral") => {
    if (!sdilejPopularStatus) return;
    sdilejPopularStatus.textContent = message || "";
    sdilejPopularStatus.dataset.mode = mode;
  };

  const parseSize = (value) => {
    const match = String(value || "").match(/(\d+(?:[.,]\d+)?)\s*([kmgt])?b/i);
    if (!match) return 0;
    const unit = (match[2] || "").toLowerCase();
    return Number(match[1].replace(",", ".")) * ({ k: 1024, m: 1024 ** 2, g: 1024 ** 3, t: 1024 ** 4 }[unit] || 1);
  };

  const renderPopular = () => {
    if (!sdilejPopularResults) return;
    const filter = (sdilejPopularFilter?.value || "").trim().toLowerCase();
    const type = sdilejPopularType?.value || "all";
    const sort = sdilejPopularSort?.value || "source";
    const items = popularItems
      .filter((item) => type === "all" || item.media_kind === type)
      .filter((item) => !filter || [item.title, ...(item.detected_languages || [])].join(" ").toLowerCase().includes(filter));

    if (sort === "title") items.sort((left, right) => String(left.title || "").localeCompare(String(right.title || "")));
    if (sort === "size_asc") items.sort((left, right) => parseSize(left.size) - parseSize(right.size));
    if (sort === "size_desc") items.sort((left, right) => parseSize(right.size) - parseSize(left.size));

    if (!items.length) {
      sdilejPopularResults.innerHTML = `<div class="download-empty">No popular files match these filters.</div>`;
      return;
    }

    sdilejPopularResults.innerHTML = items.map((item) => {
      const isTv = item.media_kind === "tv" && item.show_name;
      const languages = Array.isArray(item.detected_languages) ? item.detected_languages.join(", ") : "";
      return `
        <article class="movie-discovery-card sdilej-popular-card" data-kind="${esc(item.media_kind || "movie")}">
          ${item.thumbnail_url ? `<img src="${esc(item.thumbnail_url)}" alt="" loading="lazy" />` : `<div class="movie-discovery-poster-fallback">No preview</div>`}
          <div class="movie-discovery-body">
            <div class="movie-discovery-head"><strong>${esc(item.title || "Untitled file")}</strong></div>
            <div class="movie-discovery-meta">
              <span>${esc(isTv ? "TV episode" : "Movie / file")}</span>
              <span>${esc(item.size || "size n/a")}</span>
              ${item.duration ? `<span>${esc(item.duration)}</span>` : ""}
              ${languages ? `<span>${esc(languages)}</span>` : ""}
            </div>
            <a href="${esc(item.detail_url || "#")}" target="_blank" rel="noreferrer">Open on Sdilej</a>
            <div class="movie-discovery-actions">
              <button type="button" class="sdilej-popular-search btn btn-primary btn-sm" data-search-query="${esc(item.search_query || item.title || "")}">${esc(isTv ? "Search episode alternatives" : "Search all alternatives")}</button>
              ${isTv ? `<button type="button" class="sdilej-popular-tv btn btn-secondary btn-sm" data-show-name="${esc(item.show_name)}">Open TV show</button>` : ""}
            </div>
          </div>
        </article>
      `;
    }).join("");

    sdilejPopularResults.querySelectorAll(".sdilej-popular-search").forEach((button) => {
      button.addEventListener("click", () => {
        const query = button.dataset.searchQuery || "";
        window.location.href = `/?${new URLSearchParams({ query, category: "video", sort: "relevance" }).toString()}#search`;
      });
    });
    sdilejPopularResults.querySelectorAll(".sdilej-popular-tv").forEach((button) => {
      button.addEventListener("click", () => openTvSearch?.(button.dataset.showName || ""));
    });
  };

  const loadPopular = async (force = false) => {
    if (popularLoaded && !force) {
      renderPopular();
      return;
    }
    setPopularStatus("Loading current popular files from Sdilej...", "neutral");
    sdilejPopularRefreshBtn && (sdilejPopularRefreshBtn.disabled = true);
    const { ok, data } = await api.listSdilejPopular();
    sdilejPopularRefreshBtn && (sdilejPopularRefreshBtn.disabled = false);
    if (!ok) {
      setPopularStatus(data?.error || "Popular files could not be loaded.", "error");
      sdilejPopularResults.innerHTML = `<div class="download-empty">${esc(data?.hint || data?.error || "Popular files could not be loaded.")}</div>`;
      return;
    }
    popularItems = Array.isArray(data.items) ? data.items : [];
    popularLoaded = true;
    renderPopular();
    setPopularStatus(`Loaded ${popularItems.length} files in the current Sdilej order.`, "ok");
  };

  const setDiscoverySource = (source) => {
    const popular = source === "sdilej";
    const archive = source === "archive";
    movieDiscoverySourceBtn?.classList.toggle("active", !popular && !archive);
    movieDiscoverySourceBtn?.setAttribute("aria-selected", !popular && !archive ? "true" : "false");
    sdilejPopularSourceBtn?.classList.toggle("active", popular);
    sdilejPopularSourceBtn?.setAttribute("aria-selected", popular ? "true" : "false");
    archiveSourceBtn?.classList.toggle("active", archive);
    archiveSourceBtn?.setAttribute("aria-selected", archive ? "true" : "false");
    movieDiscoverySourcePanel?.classList.toggle("hidden", popular || archive);
    sdilejPopularSourcePanel?.classList.toggle("hidden", !popular);
    archiveSourcePanel?.classList.toggle("hidden", !archive);
    if (popular) loadPopular();
  };

  const renderMovies = (items) => {
    const discoveryItems = Array.isArray(items) ? items : [];
    if (!discoveryItems.length) {
      movieDiscoveryResults.innerHTML = `<div class="download-empty">No movies were found for this discovery filter.</div>`;
      return;
    }
    movieDiscoveryResults.innerHTML = discoveryItems.map((item) => {
      const availability = item.availability || {};
      const best = availability.best_result || null;
      const status = availability.status || "not_found";
      const reliableBest = status === "available" ? best : null;
      return `
        <article class="movie-discovery-card" data-status="${esc(status)}">
          ${item.poster_url ? `<img src="${esc(item.poster_url)}" alt="" loading="lazy" />` : `<div class="movie-discovery-poster-fallback">No poster</div>`}
          <div class="movie-discovery-body">
            <div class="movie-discovery-head">
              <strong>${esc(movieTitle(item))}</strong>
              <span>${esc(movieYear(item))}</span>
            </div>
            <div class="movie-discovery-meta">
              <span>TMDB ${esc(movieVoteAverage(item))}</span>
              <span>${esc(movieVoteCount(item))} votes</span>
              <span class="movie-availability" data-status="${esc(status)}">${esc(availabilityLabel(status))}</span>
            </div>
            ${item.overview ? `<p>${esc(truncateText(item.overview, 180))}</p>` : ""}
            ${availability.error ? `<div class="movie-discovery-error">${esc(availability.error)}</div>` : ""}
            ${reliableBest ? `
              <div class="movie-discovery-match">
                <span>Best sdilej match</span>
                <strong>${esc(reliableBest.title || "")}</strong>
                <small>${esc(reliableBest.size || "n/a")} · ${esc(reliableBest.primary_year || "year n/a")} · ${esc(movieLanguages(reliableBest).join(", ") || "language n/a")}</small>
              </div>
            ` : `<div class="movie-discovery-match muted">${esc(availabilityLabel(status))}: no reliable Sdilej result to queue.</div>`}
            <div class="movie-discovery-actions">
              <button
                type="button"
                class="movie-discovery-search btn btn-secondary btn-sm"
                data-search-title="${esc(movieTitle(item))}"
                data-search-year="${esc(item.year || "")}"
              >
                Search English 1080p
              </button>
              ${reliableBest ? `
                <button
                  type="button"
                  class="movie-discovery-queue btn btn-primary btn-sm"
                  data-file-id="${esc(reliableBest.file_id || "")}"
                  data-title="${esc(reliableBest.title || "")}"
                  data-detail-url="${esc(reliableBest.detail_url || "")}"
                  data-status="${esc(status)}"
                >
                  Add match to queue
                </button>
              ` : ""}
            </div>
          </div>
        </article>
      `;
    }).join("");

    movieDiscoveryResults.querySelectorAll(".movie-discovery-search").forEach((btn) => {
      btn.addEventListener("click", () => {
        const title = btn.dataset.searchTitle || "";
        const params = new URLSearchParams({
          query: `${title} 1080p`.trim(),
          category: "video",
          language: "EN",
          language_scope: "audio",
          sort: "size_asc",
        });
        if (/^(19|20)\d{2}$/.test(btn.dataset.searchYear || "")) {
          params.set("release_year", btn.dataset.searchYear);
        }
        window.location.href = `/?${params.toString()}#search`;
      });
    });

    movieDiscoveryResults.querySelectorAll(".movie-discovery-queue").forEach((btn) => {
      btn.addEventListener("click", async () => {
        await openQueueDialog({
          intent: "enqueue",
          detailUrl: btn.dataset.detailUrl,
          fileId: btn.dataset.fileId ? Number(btn.dataset.fileId) : null,
          title: btn.dataset.title || "",
          preferredMode: "premium",
          destinationPreset: "movies",
          mediaKind: "movie",
          isKids: false,
        });
      });
    });
  };

  const loadGenres = async () => {
    if (genresLoaded) return;
    const { ok, data } = await api.listMovieDiscoveryGenres("sk-SK");
    if (!ok || !data.configured) {
      setStatus(data?.hint || "Set TMDB_BEARER_TOKEN to enable movie discovery.", "warning");
      return;
    }
    if (movieDiscoveryGenre) {
      Array.from(movieDiscoveryGenre.options)
        .filter((option) => option.value)
        .forEach((option) => option.remove());
    }
    (Array.isArray(data.items) ? data.items : []).forEach((genre) => {
      if (!genre?.id || !genre?.name) return;
      const option = document.createElement("option");
      option.value = String(genre.id);
      option.textContent = genre.name;
      movieDiscoveryGenre?.appendChild(option);
    });
    genresLoaded = true;
  };

  movieDiscoveryForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    setStatus("Loading TMDB movies and checking sdilej availability...", "neutral");
    movieDiscoveryResults.innerHTML = "";
    const params = {
      mode: movieDiscoveryMode?.value || "trending",
      time_window: movieDiscoveryWindow?.value || "week",
      limit: movieDiscoveryLimit?.value || "12",
      language: "sk-SK",
      region: "SK",
    };
    if (movieDiscoveryGenre?.value) params.genre = movieDiscoveryGenre.value;
    if (movieDiscoveryYear?.value) params.year = movieDiscoveryYear.value;
    const { ok, data } = await api.discoverMovies(params);
    if (!ok || !data.configured) {
      setStatus(data?.hint || data?.error || "Movie discovery is not configured.", "warning");
      movieDiscoveryResults.innerHTML = `<div class="download-empty">${esc(data?.hint || data?.error || "Movie discovery is not configured.")}</div>`;
      return;
    }
    renderMovies(data.items || []);
    const items = Array.isArray(data.items) ? data.items : [];
    const availableCount = items.filter((item) => item?.availability?.status === "available").length;
    const checkedCount = items.filter((item) => item?.availability?.status !== "error").length;
    setStatus(`Loaded ${availableCount} available movies from ${items.length}. Checked ${checkedCount}.`, "ok");
  });

  movieDiscoverySourceBtn?.addEventListener("click", () => setDiscoverySource("movies"));
  sdilejPopularSourceBtn?.addEventListener("click", () => setDiscoverySource("sdilej"));
  archiveSourceBtn?.addEventListener("click", () => setDiscoverySource("archive"));

  archiveSearchForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    const query = archiveSearchQuery?.value.trim() || "";
    if (!query) return;
    setArchiveStatus("Searching explicitly licensed Archive media...", "neutral");
    const { ok, data } = await api.searchInternetArchive({
      query,
      mediaType: archiveMediaType?.value || "movies",
      limit: 12,
    });
    if (!ok) {
      setArchiveStatus(data?.error || "Internet Archive search failed.", "error");
      archiveSearchResults.innerHTML = `<div class="download-empty">${esc(data?.hint || data?.error || "Search failed.")}</div>`;
      return;
    }
    const items = Array.isArray(data.items) ? data.items : [];
    renderArchiveResults(items);
    setArchiveStatus(`Found ${items.length} explicitly licensed items.`, items.length ? "ok" : "warning");
  });
  sdilejPopularRefreshBtn?.addEventListener("click", () => loadPopular(true));
  [sdilejPopularFilter, sdilejPopularType, sdilejPopularSort].forEach((element) => {
    element?.addEventListener(element === sdilejPopularFilter ? "input" : "change", renderPopular);
  });

  loadGenres();

  return { loadGenres };
};
