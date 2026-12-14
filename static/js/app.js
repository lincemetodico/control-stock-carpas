const state = {
  carpas: [],
  activeCarpa: null,
  activeMarker: null,
  pendingMarker: null,
  deletingCarpa: null,
  deletingReview: null,
  toastTimer: null
};

const $ = (selector, root = document) => root.querySelector(selector);
const csrfToken = $('meta[name="csrf-token"]')?.content;
const escapeHtml = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
}[char]));
const number = (value) => Number(value || 0);

async function api(url, options = {}) {
  const method = String(options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  if (csrfToken && !["GET", "HEAD", "OPTIONS"].includes(method)) {
    headers.set("X-CSRF-Token", csrfToken);
  }
  const response = await fetch(url, { ...options, headers });
  const result = await response.json().catch(() => ({}));
  if (response.status === 401) {
    const next = `${window.location.pathname}${window.location.search}`;
    window.location.assign(`/login?next=${encodeURIComponent(next)}`);
  }
  if (!response.ok) throw new Error(result.error || "No se pudo completar la operación.");
  return result;
}

function missingCounts(review, general = {}) {
  return {
    stakes: Math.max(0, number(general.stakes) - number(review.stakes_has), number(review.stakes_missing)),
    poles: number(review.poles_missing),
    guylines: number(review.guylines_missing)
  };
}

function missingSummary(missing) {
  return [
    [missing.stakes, "estaca", "estacas"],
    [missing.poles, "parante", "parantes"],
    [missing.guylines, "viento", "vientos"]
  ].filter(([count]) => count > 0)
    .map(([count, singular, plural]) => `${count} ${count === 1 ? singular : plural}`)
    .join(", ");
}

function missingMessage(missing) {
  const total = Object.values(missing).reduce((sum, count) => sum + count, 0);
  return `${total === 1 ? "Falta" : "Faltan"} ${missingSummary(missing)}`;
}

function observationIndicatesIssue(value) {
  const text = String(value || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLocaleLowerCase("es");
  if (/(?:falt|menos|rot|romp|danad|descos|rasgad|agujer|rajad|partid|abiert|no funciona|no sirve|no cierra|suelto|desgast|perdid|repar|fall|defect|problem|quebrad|\bmal\b|flojo|no ajusta|no tiene|oxid)/.test(text)) {
    return true;
  }
  return !/\b(?:todo en orde+n+|todo bien|sin novedad(?:es)?|en buen estado|sin faltantes|sin problemas|complet[oa]|correct[oa]|ok)\b/.test(text);
}

function isClearObservation(value) {
  return /^\s*[-–—]\s*$/.test(String(value || ""));
}

function lastClearReviewIndex(reviews) {
  let clearIndex = -1;
  reviews.forEach((review, index) => {
    if (isClearObservation(review.observations)) clearIndex = index;
  });
  return clearIndex;
}

function alertSummary(carpa) {
  const reviews = validReviews(carpa);
  const activeReviews = reviews.slice(lastClearReviewIndex(reviews) + 1);
  const latest = activeReviews[activeReviews.length - 1];
  const missing = latest ? missingCounts(latest, carpa.general) : null;
  const note = [...activeReviews].reverse().find((review) => String(review.observations || "").trim())?.observations || "";
  const issues = [];
  if (missing?.stakes) issues.push(missingMessage({ stakes: missing.stakes, poles: 0, guylines: 0 }));
  if (missing?.poles) issues.push(missingMessage({ stakes: 0, poles: missing.poles, guylines: 0 }));
  if (missing?.guylines) issues.push(missingMessage({ stakes: 0, poles: 0, guylines: missing.guylines }));
  if (note && observationIndicatesIssue(note)) issues.push(`Observación: ${note}`);
  for (const marker of carpa.markers || []) {
    const description = String(marker.description || "").trim();
    if (description && observationIndicatesIssue(description)) {
      issues.push(`Punto de revisión: ${description}`);
    }
  }
  return {
    missingTotal: missing ? Object.values(missing).reduce((total, count) => total + count, 0) : 0,
    issues
  };
}

function validReviews(carpa) {
  return (carpa.reviews || []).filter((review) => {
    const value = String(review.date || "").trim();
    return /^\d{4}-\d{2}-\d{2}$/.test(value) && Number.isFinite(Date.parse(value));
  });
}

function coverPhoto(carpa) {
  const photos = carpa.photos || [];
  return photos.find((photo) => photo.url === carpa.cover_photo) || null;
}

function openNewCarpaDialog() {
  $("#carpaForm").reset();
  openDialog("carpaDialog");
}

function renderCards() {
  const query = $("#searchInput").value.trim().toLocaleLowerCase("es");
  const filtered = state.carpas.filter((carpa) => {
    const searchable = [
      carpa.title, carpa.general?.rama, carpa.general?.color, carpa.general?.nomenclature,
      carpa.description, ...(carpa.reviews || []).flatMap((review) => [
        review.observations, review.responsible, review.stakes_missing,
        review.poles_missing, review.guylines_missing
      ])
    ].join(" ").toLocaleLowerCase("es");
    return searchable.includes(query);
  });
  $("#totalCount").textContent = state.carpas.length;
  $("#missingCount").textContent = state.carpas.filter((carpa) => alertSummary(carpa).missingTotal > 0).length;
  $("#notesCount").textContent = state.carpas.filter((carpa) => alertSummary(carpa).note).length;
  $("#resultsSummary").textContent = query
    ? `${filtered.length} resultado${filtered.length === 1 ? "" : "s"}`
    : `${filtered.length} carpa${filtered.length === 1 ? "" : "s"} registrada${filtered.length === 1 ? "" : "s"}`;
  const grid = $("#carpaGrid");
  if (!filtered.length) {
    grid.innerHTML = state.carpas.length
      ? `<div class="empty-state"><div class="empty-icon">⌕</div><h3>No encontramos coincidencias</h3><p>Prueba con otro nombre, rama, color u observación.</p></div>`
      : `<div class="empty-state"><div class="empty-icon">⌂</div><h3>Tu inventario empieza aquí</h3><p>Importa el Excel o pulsa <b>Nueva carpa</b> para crear el primer registro.</p></div>`;
    return;
  }
  grid.innerHTML = filtered.map((carpa) => {
    const alert = alertSummary(carpa);
    const firstPhoto = coverPhoto(carpa)?.url;
    const people = number(carpa.general?.people);
    const reviews = validReviews(carpa);
    return `<article class="carpa-card" data-open="${escapeHtml(carpa.id)}" tabindex="0" role="group" aria-label="${escapeHtml(carpa.title)}">
      <div class="card-cover">${firstPhoto ? `<img src="${escapeHtml(firstPhoto)}" alt="Foto de ${escapeHtml(carpa.title)}" loading="lazy">` : ""}
        <span class="card-number">${escapeHtml(carpa.title)}</span>
        ${alert.issues.length ? `<span class="card-alert" title="${escapeHtml(alert.issues.join(" · "))}" aria-label="Alerta: ${escapeHtml(alert.issues.join(". "))}">!</span>` : ""}
      </div>
      <div class="card-content"><div class="card-title-row"><h3 class="card-title">${escapeHtml(carpa.title)}</h3></div>
        <div class="card-tags"><span class="tag">${people || "—"} personas</span><span class="tag">${number(carpa.general?.stakes)} estacas esperadas</span></div>
        ${alert.issues.length ? `<div class="card-issues">${alert.issues.map((issue) => `<div>${escapeHtml(issue)}</div>`).join("")}</div>` : ""}
        <div class="card-bottom"><span>${carpa.photos?.length || 0} foto${carpa.photos?.length === 1 ? "" : "s"}</span><span>${reviews.length} ${(reviews.length === 1 ? "revisión" : "revisiones")}</span></div>
      </div>
    </article>`;
  }).join("");
}

async function loadCarpas() {
  state.carpas = await api("/api/carpas");
  renderCards();
}

function openCarpa(id) {
  const carpa = state.carpas.find((item) => item.id === id);
  if (!carpa) return;
  state.activeCarpa = carpa;
  renderDetail(carpa);
  $("#detailPanel").hidden = false;
  document.body.style.overflow = "hidden";
}

function renderDetail(carpa) {
  const general = carpa.general || {};
  const allReviews = validReviews(carpa);
  const clearIndex = lastClearReviewIndex(allReviews);
  const reviews = allReviews.map((review, index) => ({
    review,
    index,
    reviewIndex: (carpa.reviews || []).indexOf(review)
  })).reverse();
  const photos = carpa.photos || [];
  $("#detailContent").innerHTML = `
    <header class="detail-header"><p class="eyebrow">DETALLE DEL EQUIPO</p><h2>${escapeHtml(carpa.title)}</h2>
      <div class="detail-subtitle">Inventario y revisiones</div>
    </header>
    <div class="detail-actions"><button class="button button-outline" data-action="edit-title">Editar título</button><button class="button button-primary" data-action="add-review">＋ Registrar revisión</button><button class="button button-danger" data-delete-carpa="${escapeHtml(carpa.id)}">Eliminar carpa</button></div>
    <section class="detail-block"><div class="detail-section-heading"><h3>Datos generales</h3><button class="button button-outline" data-action="edit-general">Editar datos</button></div><div class="detail-facts">
      ${fact("Cantidad de personas", general.people)}${fact("Estacas totales esperadas", general.stakes)}
      <div class="fact fact-wide"><span>Descripción</span><strong>${escapeHtml(carpa.description || "—")}</strong></div>
    </div></section>
    <section class="detail-block"><h3>Fotos y puntos de revisión</h3>
      ${photos.length ? `<div class="photo-grid">${photos.map((photo) => photoBlock(carpa, photo, photos)).join("")}</div>` : `<p class="empty-hint">Aún no hay fotos. Importa una hoja con imágenes o añade fotos al crear una carpa.</p>`}
    </section>
    <section class="detail-block"><h3>Historial de revisiones <span class="tag">${reviews.length}</span></h3>
      ${reviews.length ? reviews.map(({ review, index, reviewIndex }) => reviewBlock(review, general, index > clearIndex, reviewIndex)).join("") : `<p class="empty-hint">Todavía no hay revisiones con fecha registrada.</p>`}
    </section>`;
}

function fact(label, value) {
  return `<div class="fact"><span>${escapeHtml(label)}</span><strong>${escapeHtml(value ?? "—") || "—"}</strong></div>`;
}

function photoBlock(carpa, photo, photos) {
  const markers = (carpa.markers || []).filter((marker) => !marker.photo || marker.photo === photo.url);
  const isCover = carpa.cover_photo === photo.url;
  return `<div class="photo-wrap"><div class="photo-stage" data-photo="${escapeHtml(photo.url)}">
    <img src="${escapeHtml(photo.url)}" alt="${escapeHtml(photo.name || "Foto de carpa")}" loading="lazy">
    ${markers.map((marker) => `<button class="marker-pin" data-marker="${escapeHtml(marker.id)}" style="left:${number(marker.x)}%;top:${number(marker.y)}%" title="${escapeHtml(marker.description)}" aria-label="Editar punto: ${escapeHtml(marker.description)}"><span>•</span></button>`).join("")}
    </div><div class="photo-caption"><span>${escapeHtml(photo.name || `Foto ${photos.indexOf(photo) + 1}`)} · Haz clic en la imagen para añadir un punto</span>
      ${isCover ? `<button class="cover-selected" data-action="remove-cover">Quitar portada</button>` : `<button class="cover-select" data-action="set-cover" data-photo="${escapeHtml(photo.url)}">Usar en portada</button>`}
    </div></div>`;
}

function reviewBlock(review, general, alertsActive, reviewIndex) {
  const actual = number(review.stakes_has);
  const missing = alertsActive ? missingCounts(review, general) : { stakes: 0, poles: 0, guylines: 0 };
  const missingTotal = Object.values(missing).reduce((total, count) => total + count, 0);
  const hasObservationIssue = alertsActive && observationIndicatesIssue(review.observations);
  const showWarning = missingTotal > 0 || hasObservationIssue;
  const photos = review.photos || [];
  return `<article class="review-item"><div class="review-top"><span>${escapeHtml(review.date)}</span><span>${escapeHtml(review.responsible || "Sin responsable")}</span></div>
    <div class="review-stats"><span class="tag ${showWarning ? "tag-warn" : ""}">Estacas que tiene: ${actual}</span>
    ${missingTotal ? `<span class="review-warning"><b>!</b> ${escapeHtml(missingMessage(missing))}</span>` : ""}</div>
    ${review.observations ? `<p class="review-note">${showWarning ? `<span class="observation-alert" aria-label="Hay elementos faltantes">!</span>` : ""}${escapeHtml(review.observations)}</p>` : ""}
    ${photos.length ? `<div class="review-photos">${photos.map((photo) => `<a href="${escapeHtml(photo.url)}" target="_blank" rel="noopener"><img src="${escapeHtml(photo.url)}" alt="${escapeHtml(photo.name || "Foto de revisión")}" loading="lazy"></a>`).join("")}</div>` : ""}
    <div class="review-actions"><button type="button" class="button button-danger button-small" data-delete-review="${reviewIndex}">Eliminar revisión</button></div>
    </article>`;
}

function openDialog(id) {
  const dialog = document.getElementById(id);
  if (!dialog.open) dialog.showModal();
}

function openDeleteDialog(carpaId) {
  const carpa = state.carpas.find((item) => item.id === carpaId);
  if (!carpa) return;
  state.deletingCarpa = carpa;
  state.deletingReview = null;
  $("#deleteHeading").textContent = `¿Eliminar ${carpa.title}?`;
  $("#deleteConfirmationText").textContent = "Confirmo que quiero eliminar esta carpa y todos sus datos.";
  $("#confirmDelete").textContent = "Eliminar definitivamente";
  $("#deleteFirstStep").hidden = false;
  $("#deleteSecondStep").hidden = true;
  $("#deleteConfirmation").checked = false;
  $("#confirmDelete").disabled = true;
  openDialog("deleteDialog");
}

function openDeleteReviewDialog(carpaId, reviewIndex) {
  const carpa = state.carpas.find((item) => item.id === carpaId);
  const review = carpa?.reviews?.[reviewIndex];
  if (!carpa || !review) return;
  state.deletingCarpa = null;
  state.deletingReview = { carpaId, reviewIndex, review };
  $("#deleteHeading").textContent = `¿Eliminar la revisión del ${review.date}?`;
  $("#deleteConfirmationText").textContent = "Confirmo que quiero eliminar esta revisión y sus fotos.";
  $("#confirmDelete").textContent = "Eliminar revisión";
  $("#deleteFirstStep").hidden = false;
  $("#deleteSecondStep").hidden = true;
  $("#deleteConfirmation").checked = false;
  $("#confirmDelete").disabled = true;
  openDialog("deleteDialog");
}

function closeDetail() {
  $("#detailPanel").hidden = true;
  document.body.style.overflow = "";
  state.activeCarpa = null;
}

function showToast(message, error = false) {
  const toast = $("#toast");
  toast.textContent = message;
  toast.classList.toggle("error", error);
  toast.classList.add("show");
  clearTimeout(state.toastTimer);
  state.toastTimer = setTimeout(() => toast.classList.remove("show"), 2800);
}

function showImportMessage(message, error = false) {
  const box = $("#importMessage");
  box.textContent = message;
  box.hidden = false;
  box.classList.toggle("error", error);
}

async function importFile(file) {
  if (!file) return;
  const importButton = $("#importButton");
  const fileInput = $("#excelFile");
  const form = new FormData();
  form.append("file", file);
  fileInput.value = "";
  importButton.disabled = true;
  fileInput.disabled = true;
  showImportMessage("Procesando el Excel y sus imágenes. Espera a que termine la importación.");
  try {
    const result = await api("/api/import", { method: "POST", body: form });
    showImportMessage(`${result.message} Se guardaron ${result.photos} imágenes.`);
    await loadCarpas();
  } catch (error) {
    const message = error instanceof TypeError
      ? "Se interrumpió la conexión durante la importación. Espera a que el servicio responda antes de volver a intentarlo."
      : error.message;
    showImportMessage(message, true);
  } finally {
    importButton.disabled = false;
    fileInput.disabled = false;
  }
}

function markerDialog(marker, coordinates, photoUrl) {
  state.activeMarker = marker || null;
  state.pendingMarker = coordinates ? { ...coordinates, photo: photoUrl } : null;
  $("#markerHeading").textContent = marker ? "Editar marcador" : "Nuevo marcador";
  $("#markerForm").elements.description.value = marker?.description || "";
  $("#deleteMarker").hidden = !marker;
  openDialog("markerDialog");
  $("#markerForm").elements.description.focus();
}

$("#newCarpaButton").addEventListener("click", openNewCarpaDialog);
$("#importButton").addEventListener("click", () => $("#excelFile").click());
$("#excelFile").addEventListener("change", (event) => importFile(event.target.files[0]));
$("#searchInput").addEventListener("input", renderCards);
document.addEventListener("keydown", (event) => {
  if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
    event.preventDefault();
    $("#searchInput").focus();
  }
});
document.addEventListener("click", (event) => {
  const closeButton = event.target.closest("[data-close]");
  if (closeButton) document.getElementById(closeButton.dataset.close).close();
  const deleteReviewButton = event.target.closest("[data-delete-review]");
  if (deleteReviewButton) {
    event.stopPropagation();
    openDeleteReviewDialog(state.activeCarpa?.id, Number(deleteReviewButton.dataset.deleteReview));
    return;
  }
  const deleteButton = event.target.closest("[data-delete-carpa]");
  if (deleteButton) {
    event.stopPropagation();
    openDeleteDialog(deleteButton.dataset.deleteCarpa);
    return;
  }
  if (event.target.closest('[data-action="edit-title"]')) {
    if (!state.activeCarpa) return;
    $("#titleForm").elements.title.value = state.activeCarpa.title;
    openDialog("titleDialog");
  }
  if (event.target.closest('[data-action="edit-general"]')) {
    if (!state.activeCarpa) return;
    const form = $("#generalForm");
    form.elements.people.value = state.activeCarpa.general?.people ?? 0;
    form.elements.stakes.value = state.activeCarpa.general?.stakes ?? 0;
    form.elements.description.value = state.activeCarpa.description || "";
    openDialog("generalDialog");
  }
  if (event.target.closest('[data-action="add-review"]')) {
    $("#reviewForm").reset();
    $("#reviewForm").elements.date.value = new Date().toISOString().slice(0, 10);
    $("#reviewForm").elements.stakes_has.value = "";
    $("#reviewPhotosSummary").textContent = "Opcional. Puedes seleccionar varias imágenes.";
    $("#reviewExpected").textContent = `Total esperado para esta carpa: ${number(state.activeCarpa?.general?.stakes)} estacas.`;
    openDialog("reviewDialog");
  }
  const coverButton = event.target.closest('[data-action="set-cover"], [data-action="remove-cover"]');
  if (coverButton && state.activeCarpa) {
    const carpaId = state.activeCarpa.id;
    api(`/api/carpas/${encodeURIComponent(carpaId)}/cover`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        photo_url: coverButton.dataset.action === "remove-cover" ? null : coverButton.dataset.photo
      })
    }).then(async () => {
      await loadCarpas();
      openCarpa(carpaId);
      showToast(coverButton.dataset.action === "remove-cover"
        ? "Se quitó la foto de portada."
        : "Foto de portada actualizada.");
    }).catch((error) => showToast(error.message, true));
  }
  const card = event.target.closest("[data-open]");
  if (card && !event.target.closest("button")) openCarpa(card.dataset.open);
  const pin = event.target.closest("[data-marker]");
  if (pin) {
    event.stopPropagation();
    const marker = state.activeCarpa?.markers?.find((item) => item.id === pin.dataset.marker);
    if (marker) markerDialog(marker);
  }
  if (event.target.id === "detailBackdrop" || event.target.id === "closeDetail") closeDetail();
});
$("#carpaGrid").addEventListener("keydown", (event) => {
  const card = event.target.closest("[data-open]");
  if (card && event.target === card && (event.key === "Enter" || event.key === " ")) {
    event.preventDefault();
    openCarpa(card.dataset.open);
  }
});

$("#continueDelete").addEventListener("click", () => {
  $("#deleteFirstStep").hidden = true;
  $("#deleteSecondStep").hidden = false;
});
$("#backDelete").addEventListener("click", () => {
  $("#deleteSecondStep").hidden = true;
  $("#deleteFirstStep").hidden = false;
  $("#deleteConfirmation").checked = false;
  $("#confirmDelete").disabled = true;
});
$("#deleteConfirmation").addEventListener("change", (event) => {
  $("#confirmDelete").disabled = !event.currentTarget.checked;
});
$("#deleteDialog").addEventListener("close", () => {
  state.deletingCarpa = null;
  state.deletingReview = null;
});
$("#deleteForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!$("#deleteConfirmation").checked) return;
  if (state.deletingReview) {
    const { carpaId, reviewIndex, review } = state.deletingReview;
    const button = $("#confirmDelete");
    button.disabled = true;
    try {
      const result = await api(
        `/api/carpas/${encodeURIComponent(carpaId)}/reviews/${reviewIndex}`,
        {
          method: "DELETE",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            confirm_date: review.date,
            confirm_responsible: review.responsible || ""
          })
        }
      );
      $("#deleteDialog").close();
      await loadCarpas();
      if (state.activeCarpa?.id === carpaId) openCarpa(carpaId);
      showToast(result.warning || "La revisión fue eliminada.", Boolean(result.warning));
    } catch (error) {
      showToast(error.message, true);
      button.disabled = false;
    }
    return;
  }
  if (!state.deletingCarpa) return;
  const carpa = state.deletingCarpa;
  const button = $("#confirmDelete");
  button.disabled = true;
  try {
    const result = await api(`/api/carpas/${encodeURIComponent(carpa.id)}`, {
      method: "DELETE",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm_title: carpa.title })
    });
    $("#deleteDialog").close();
    if (state.activeCarpa?.id === carpa.id) closeDetail();
    await loadCarpas();
    showToast(result.warning || `${carpa.title} fue eliminada.`, Boolean(result.warning));
  } catch (error) {
    showToast(error.message, true);
    button.disabled = false;
  }
});

$("#carpaForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = event.submitter;
  if (button) button.disabled = true;
  try {
    const carpa = await api("/api/carpas", { method: "POST", body: new FormData(form) });
    form.reset();
    $("#carpaDialog").close();
    await loadCarpas();
    openCarpa(carpa.id);
    showToast("La carpa se guardó correctamente.");
  } catch (error) {
    showToast(error.message, true);
  } finally {
    if (button) button.disabled = false;
  }
});

$("#titleForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.activeCarpa) return;
  const carpaId = state.activeCarpa.id;
  const title = event.currentTarget.elements.title.value.trim();
  try {
    await api(`/api/carpas/${encodeURIComponent(carpaId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title })
    });
    $("#titleDialog").close();
    await loadCarpas();
    openCarpa(carpaId);
    showToast("Título actualizado.");
  } catch (error) {
    showToast(error.message, true);
  }
});

$("#generalForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.activeCarpa) return;
  const form = event.currentTarget;
  const values = Object.fromEntries(new FormData(form).entries());
  const carpaId = state.activeCarpa.id;
  try {
    await api(`/api/carpas/${encodeURIComponent(carpaId)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        general: { people: values.people, stakes: values.stakes },
        description: values.description
      })
    });
    $("#generalDialog").close();
    await loadCarpas();
    openCarpa(carpaId);
    showToast("Datos generales actualizados.");
  } catch (error) {
    showToast(error.message, true);
  }
});

$("#reviewForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.activeCarpa) return;
  const formData = new FormData(event.currentTarget);
  const carpaId = state.activeCarpa.id;
  try {
    await api(`/api/carpas/${encodeURIComponent(carpaId)}/reviews`, {
      method: "POST", body: formData
    });
    $("#reviewDialog").close();
    await loadCarpas();
    openCarpa(carpaId);
    showToast("Revisión agregada al historial con sus fotos.");
  } catch (error) {
    showToast(error.message, true);
  }
});

$("#reviewPhotosButton").addEventListener("click", () => $("#reviewPhotosInput").click());
$("#reviewPhotosInput").addEventListener("change", (event) => {
  const files = Array.from(event.currentTarget.files || []);
  $("#reviewPhotosSummary").textContent = files.length
    ? files.map((file) => file.name).join(" · ")
    : "Opcional. Puedes seleccionar varias imágenes.";
});

$("#detailContent").addEventListener("click", (event) => {
  const stage = event.target.closest(".photo-stage");
  if (!stage) return;
  if (event.target.closest("[data-marker]")) return;
  const image = $("img", stage);
  const bounds = image.getBoundingClientRect();
  const x = Math.max(0, Math.min(100, ((event.clientX - bounds.left) / bounds.width) * 100));
  const y = Math.max(0, Math.min(100, ((event.clientY - bounds.top) / bounds.height) * 100));
  markerDialog(null, { x, y }, stage.dataset.photo);
});

$("#markerForm").addEventListener("submit", async (event) => {
  event.preventDefault();
  const description = event.currentTarget.elements.description.value.trim();
  const marker = state.activeMarker;
  const position = state.pendingMarker || marker;
  if (!state.activeCarpa || !position) return;
  try {
    await api(`/api/carpas/${encodeURIComponent(state.activeCarpa.id)}/markers`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ...(marker || {}), ...position, description, id: marker?.id })
    });
    $("#markerDialog").close();
    await loadCarpas();
    openCarpa(state.activeCarpa.id);
    showToast(marker ? "Marcador actualizado." : "Punto agregado a la foto.");
  } catch (error) {
    showToast(error.message, true);
  }
});

$("#deleteMarker").addEventListener("click", async () => {
  if (!state.activeCarpa || !state.activeMarker) return;
  try {
    await api(`/api/carpas/${encodeURIComponent(state.activeCarpa.id)}/markers`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: state.activeMarker.id, delete: true })
    });
    $("#markerDialog").close();
    await loadCarpas();
    openCarpa(state.activeCarpa.id);
    showToast("Marcador eliminado.");
  } catch (error) {
    showToast(error.message, true);
  }
});

loadCarpas().catch((error) => showImportMessage(error.message, true));
