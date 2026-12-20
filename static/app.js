(() => {
  "use strict";

  // 1) Confirmação segura para formulários com data-confirm
  document.addEventListener("submit", (event) => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    const message = form.getAttribute("data-confirm");
    if (message && !window.confirm(message)) {
      event.preventDefault();
    }
  });

  // 2) Botão de copiar código de protocolo
  document.querySelectorAll("[data-copy-text]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const value = btn.getAttribute("data-copy-text") || "";
      if (!value) return;
      try {
        await navigator.clipboard.writeText(value);
        const original = btn.innerHTML;
        btn.innerHTML = '<i class="bi bi-check2 me-1"></i>Copiado!';
        setTimeout(() => {
          btn.innerHTML = original;
        }, 2000);
      } catch (_) {
        // Fallback silencioso caso clipboard não esteja disponível
      }
    });
  });

  // 3) Máscara suave de telefone brasileiro
  document.querySelectorAll('input[data-phone-mask="br"]').forEach((input) => {
    input.addEventListener("input", () => {
      const raw = input.value;
      if (raw.startsWith("+")) return;
      const digits = raw.replace(/\D/g, "").slice(0, 11);
      if (digits.length <= 2) {
        input.value = digits;
      } else if (digits.length <= 6) {
        input.value = `(${digits.slice(0, 2)}) ${digits.slice(2)}`;
      } else if (digits.length <= 10) {
        input.value = `(${digits.slice(0, 2)}) ${digits.slice(2, 6)}-${digits.slice(6)}`;
      } else {
        input.value = `(${digits.slice(0, 2)}) ${digits.slice(2, 7)}-${digits.slice(7)}`;
      }
    });
  });

  // 4) Seletor interativo de horários na página /agendar
  const bookingRoot = document.getElementById("booking-root");
  if (!bookingRoot) return;

  let servicesMeta = {};
  let dentistsMeta = {};
  try {
    servicesMeta = JSON.parse(bookingRoot.dataset.services || "{}");
    dentistsMeta = JSON.parse(bookingRoot.dataset.dentists || "{}");
  } catch (_) {
    return;
  }

  const serviceSelect = document.getElementById("service_id");
  const dentistSelect = document.getElementById("dentist_id");
  const dateInput = document.getElementById("booking-date");
  const startsAtInput = document.getElementById("starts_at");
  const slotsContainer = document.getElementById("slots-container");
  const slotsHint = document.getElementById("slots-hint");

  const sumService = document.getElementById("sum-service");
  const sumDuration = document.getElementById("sum-duration");
  const sumPrice = document.getElementById("sum-price");
  const sumDentist = document.getElementById("sum-dentist");
  const sumSpecialty = document.getElementById("sum-specialty");
  const sumDatetime = document.getElementById("sum-datetime");

  function formatDateBR(isoDate) {
    if (!isoDate || !isoDate.includes("-")) return "—";
    const [y, m, d] = isoDate.split("-");
    return `${d}/${m}/${y}`;
  }

  function updateSummary() {
    const svc = servicesMeta[serviceSelect?.value];
    const den = dentistsMeta[dentistSelect?.value];

    if (svc) {
      if (sumService) sumService.textContent = svc.name;
      if (sumDuration) sumDuration.textContent = `${svc.duration_minutes} minutos`;
      if (sumPrice) sumPrice.textContent = svc.price_formatted;
    }
    if (den) {
      if (sumDentist) sumDentist.textContent = den.name;
      if (sumSpecialty) sumSpecialty.textContent = `${den.specialty} • ${den.cro}`;
    }
    if (sumDatetime) {
      const val = startsAtInput?.value || "";
      if (val.includes("T")) {
        const [d, t] = val.split("T");
        sumDatetime.textContent = `${formatDateBR(d)} às ${t.slice(0, 5)}`;
      } else {
        sumDatetime.textContent = "Selecione data e horário";
      }
    }
  }

  function renderSlotsMessage(icon, text, tone = "muted") {
    if (!slotsContainer) return;
    slotsContainer.innerHTML = `
      <div class="p-3 rounded-3 border bg-light text-${tone} small d-flex align-items-center gap-2">
        <i class="bi ${icon} fs-5"></i>
        <span>${text}</span>
      </div>`;
  }

  async function loadAvailableSlots() {
    if (!dateInput || !slotsContainer) return;
    const chosenDate = dateInput.value;
    const dentistId = dentistSelect?.value || "";
    const serviceId = serviceSelect?.value || "";

    if (!chosenDate) {
      renderSlotsMessage("bi-calendar3", "Escolha uma data acima para visualizar os horários livres.");
      return;
    }

    renderSlotsMessage("bi-hourglass-split", "Consultando horários disponíveis...", "secondary");

    try {
      const params = new URLSearchParams({
        date: chosenDate,
        dentist_id: dentistId,
        service_id: serviceId,
      });
      const resp = await fetch(`/api/availability?${params.toString()}`, {
        headers: { Accept: "application/json" },
      });
      if (!resp.ok) {
        renderSlotsMessage("bi-exclamation-circle", "Não foi possível carregar os horários. Tente outra data.", "danger");
        return;
      }
      const data = await resp.json();
      const slots = data.slots || [];

      if (slotsHint) {
        slotsHint.textContent = `Duração estimada: ${data.duration_minutes} min`;
      }

      if (slots.length === 0) {
        if (startsAtInput && startsAtInput.value.startsWith(chosenDate)) {
          startsAtInput.value = "";
        }
        renderSlotsMessage(
          "bi-calendar-x",
          "Nenhum horário disponível nesta data (domingos, horários passados ou agenda lotada). Experimente outro dia.",
          "secondary"
        );
        updateSummary();
        return;
      }

      const grid = document.createElement("div");
      grid.className = "slot-grid";
      const currentVal = startsAtInput?.value || "";
      let matchedCurrent = false;

      slots.forEach((slot) => {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "slot-btn";
        btn.textContent = slot.time;
        btn.title = `${slot.time} – ${slot.end_time}`;
        btn.dataset.startsAt = slot.starts_at;

        if (currentVal === slot.starts_at) {
          btn.classList.add("is-selected");
          matchedCurrent = true;
        }

        btn.addEventListener("click", () => {
          grid.querySelectorAll(".slot-btn").forEach((b) => b.classList.remove("is-selected"));
          btn.classList.add("is-selected");
          if (startsAtInput) {
            startsAtInput.value = slot.starts_at;
          }
          updateSummary();
        });

        grid.appendChild(btn);
      });

      if (!matchedCurrent && startsAtInput && startsAtInput.value.startsWith(chosenDate)) {
        startsAtInput.value = "";
      }

      slotsContainer.innerHTML = "";
      slotsContainer.appendChild(grid);
      updateSummary();
    } catch (_) {
      renderSlotsMessage("bi-wifi-off", "Erro de conexão ao consultar horários. Recarregue a página.", "danger");
    }
  }

  // Inicializa data padrão (próximo dia útil se vazio)
  if (startsAtInput && startsAtInput.value && startsAtInput.value.includes("T") && dateInput) {
    dateInput.value = startsAtInput.value.split("T")[0];
  } else if (dateInput && !dateInput.value) {
    const candidate = new Date();
    candidate.setDate(candidate.getDate() + 1);
    if (candidate.getDay() === 0) {
      candidate.setDate(candidate.getDate() + 1);
    }
    const yyyy = candidate.getFullYear();
    const mm = String(candidate.getMonth() + 1).padStart(2, "0");
    const dd = String(candidate.getDate()).padStart(2, "0");
    dateInput.value = `${yyyy}-${mm}-${dd}`;
  }

  serviceSelect?.addEventListener("change", () => {
    updateSummary();
    loadAvailableSlots();
  });
  dentistSelect?.addEventListener("change", () => {
    updateSummary();
    loadAvailableSlots();
  });
  dateInput?.addEventListener("change", () => {
    if (startsAtInput) startsAtInput.value = "";
    updateSummary();
    loadAvailableSlots();
  });

  updateSummary();
  loadAvailableSlots();
})();
