/* Add / edit campaign: post preview on blur, then save. */

(function () {
  const form = document.getElementById("campaign-form");
  if (!form) return;

  const postInput = document.getElementById("post_id");
  const keywordsInput = document.getElementById("keywords");
  const replyInput = document.getElementById("comment_reply");
  const dmInput = document.getElementById("dm_message");
  const activeInput = document.getElementById("is_active");
  const submitBtn = document.getElementById("submit-btn");
  const previewEl = document.getElementById("post-preview");
  const metaEl = document.getElementById("post-meta");

  const mode = form.dataset.mode || "new";
  const campaignId = form.dataset.campaignId || "";
  let lastLoadedId = null;

  function setPreview(state, message) {
    previewEl.className = "preview-media" + (state === "error" ? " is-error" : "");
    previewEl.innerHTML = "";
    const empty = document.createElement("div");
    empty.className = "preview-empty";
    empty.textContent = message;
    previewEl.appendChild(empty);
    metaEl.innerHTML = "";
  }

  function renderPost(post) {
    previewEl.className = "preview-media";
    previewEl.innerHTML = "";
    if (post.thumbnail_url) {
      const img = document.createElement("img");
      img.src = post.thumbnail_url;
      img.alt = "Instagram post preview";
      previewEl.appendChild(img);
    } else {
      const empty = document.createElement("div");
      empty.className = "preview-empty";
      empty.textContent = "This post has no preview image.";
      previewEl.appendChild(empty);
    }

    metaEl.innerHTML = "";
    const caption = document.createElement("p");
    caption.className = "preview-caption";
    caption.textContent = post.caption || "No caption on this post.";
    metaEl.appendChild(caption);

    const row = document.createElement("div");
    row.className = "preview-meta-row";

    const type = document.createElement("span");
    type.className = "pill";
    type.innerHTML = '<span class="dot"></span>';
    type.appendChild(document.createTextNode(String(post.media_type || "POST").replace(/_/g, " ").toLowerCase()));
    row.appendChild(type);

    if (post.permalink) {
      const link = document.createElement("a");
      link.href = post.permalink;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = "Open on Instagram";
      row.appendChild(link);
    }
    metaEl.appendChild(row);
  }

  async function loadPreview() {
    const postId = postInput.value.trim();
    if (!postId) {
      lastLoadedId = null;
      setPreview("empty", "Enter a Post ID to load the post.");
      return;
    }
    if (!/^\d+$/.test(postId)) {
      lastLoadedId = null;
      setPreview("error", "Post ID should be the numeric media ID, for example 17912345678901234.");
      return;
    }
    if (postId === lastLoadedId) return;

    previewEl.className = "preview-media is-loading";
    previewEl.innerHTML = '<div class="preview-empty">Loading preview…</div>';
    metaEl.innerHTML = "";
    try {
      const data = await api("/api/posts/" + postId + "/preview");
      lastLoadedId = postId;
      renderPost(data.post);
    } catch (err) {
      lastLoadedId = null;
      setPreview("error", err.message);
    }
  }

  postInput.addEventListener("blur", loadPreview);
  postInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      postInput.blur();
    }
  });

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const payload = {
      post_id: postInput.value.trim(),
      keywords: keywordsInput.value.trim(),
      comment_reply: replyInput.value.trim(),
      dm_message: dmInput.value.trim(),
      is_active: activeInput.checked,
    };

    if (!payload.post_id || !payload.keywords || !payload.comment_reply || !payload.dm_message) {
      toast("Fill in the Post ID, at least one keyword, the reply and the DM.", "error");
      return;
    }

    submitBtn.disabled = true;
    submitBtn.textContent = mode === "edit" ? "Saving…" : "Creating…";
    try {
      if (mode === "edit") {
        await api("/api/campaigns/" + campaignId, { method: "PUT", body: JSON.stringify(payload) });
      } else {
        await api("/api/campaigns", { method: "POST", body: JSON.stringify(payload) });
      }
      window.location.href = "/dashboard/campaigns";
    } catch (err) {
      toast(err.message, "error");
      submitBtn.disabled = false;
      submitBtn.textContent = mode === "edit" ? "Save changes" : "Create campaign";
    }
  });

  if (postInput.value.trim()) {
    loadPreview();
  }
})();
