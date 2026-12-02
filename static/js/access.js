/** Configuración: correo de verificación y listas blanca/negra de IP públicas. */
(function () {
  const $ = (id) => document.getElementById(id);
  const provider = $("mail-provider");
  const passwordType = $("mail-password-type");
  let yourKey = "";

  function showMessage(id, text, kind) {
    $(id).textContent = text;
    $(id).className = "form-msg" + (kind ? " " + kind : "");
  }

  async function request(url, body) {
    try {
      const response = await fetch(url, body && {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      return await response.json();
    } catch (error) {
      return { ok: false, error: "No hay respuesta válida del servidor. Recarga la página." };
    }
  }

  function updateMailHelp() {
    document.querySelectorAll(".mail-custom").forEach((el) => { el.hidden = provider.value !== "custom"; });
    const app = passwordType.value === "app";
    const texts = {
      gmail: app
        ? "Gmail: activa la verificación en dos pasos y crea una contraseña de aplicación en myaccount.google.com/apppasswords."
        : "Gmail ya no acepta la contraseña normal desde aplicaciones: elige «Contraseña de aplicación».",
      hotmail: "Hotmail/Outlook: Microsoft puede rechazar el acceso con contraseña (normal o de aplicación). El correo de prueba te dirá si tu cuenta lo permite.",
      custom: "Usa los datos SMTP de tu proveedor. La conexión siempre va cifrada (puerto 465 SSL; otros, STARTTLS).",
    };
    $("mail-help").textContent = texts[provider.value];
  }

  function renderList(name, entries) {
    const tbody = $("access-" + name);
    tbody.replaceChildren();
    if (!entries.length) {
      const cell = tbody.insertRow().insertCell();
      cell.colSpan = 3;
      cell.textContent = "Vacía.";
      return;
    }
    entries.forEach((entry) => {
      const row = tbody.insertRow();
      const tags = (entry.server ? " (este servidor)" : "") + (entry.ip === yourKey ? " (tú)" : "");
      row.insertCell().textContent = entry.ip + tags;
      row.insertCell().textContent = entry.note || "";
      const actions = row.insertCell();
      if (entry.server) return;
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = "Quitar";
      button.addEventListener("click", () => {
        const own = name === "whitelist" && entry.ip === yourKey ? " Es tu IP actual: podrías tener que verificarte de nuevo." : "";
        if (window.confirm(`¿Quitar ${entry.ip} de la lista?${own}`)) {
          change("remove", { list: name, ip: entry.ip });
        }
      });
      actions.appendChild(button);
    });
  }

  function renderLists(data) {
    yourKey = data.your_key;
    const server = data.server_ip || "sin detectar todavía";
    const you = data.your_key || `${data.your_ip} (red local)`;
    const status = data.email.verification_enabled ? "activada" : "DESACTIVADA (configura el correo)";
    $("access-current").textContent = `IP pública del servidor: ${server} · Tu IP: ${you} · Verificación por correo: ${status}`;
    renderList("whitelist", data.whitelist);
    renderList("blacklist", data.blacklist);
  }

  function fillMail(email) {
    provider.value = email.smtp_provider;
    passwordType.value = email.smtp_password_type;
    $("mail-username").value = email.smtp_username || "";
    $("mail-recipient").value = email.smtp_recipient || "";
    $("mail-host").value = email.smtp_host || "";
    $("mail-port").value = email.smtp_port || 587;
    $("mail-password").value = "";
    $("mail-password").placeholder = email.password_configured ? "Vacío = conservar" : "";
    // Hasta que haya una cuenta guardada, se propone dejar la verificación activada.
    $("mail-verification").checked = email.password_configured ? email.verification_enabled : true;
    updateMailHelp();
  }

  async function load() {
    const data = await request("/api/access");
    if (!data.ok) return showMessage("access-msg", data.error, "error");
    renderLists(data);
    fillMail(data.email);
  }

  async function change(action, body) {
    const data = await request("/api/access/" + action, body);
    if (!data.ok) {
      showMessage("access-msg", data.error, "error");
      return false;
    }
    renderLists(data);
    showMessage("access-msg", "Lista actualizada.", "ok");
    return true;
  }

  document.querySelectorAll(".access-form").forEach((form) => {
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      const added = await change("add", {
        list: form.dataset.list,
        ip: form.elements.ip.value,
        note: form.elements.note.value,
      });
      if (added) form.reset();
    });
  });

  $("mail-save-btn").addEventListener("click", async () => {
    const button = $("mail-save-btn");
    button.disabled = true;
    showMessage("mail-msg", "Enviando correo de prueba…");
    const data = await request("/api/settings/email", {
      smtp_provider: provider.value,
      smtp_password_type: passwordType.value,
      smtp_username: $("mail-username").value,
      smtp_password: $("mail-password").value,
      smtp_recipient: $("mail-recipient").value,
      smtp_host: $("mail-host").value,
      smtp_port: $("mail-port").value,
      verification_enabled: $("mail-verification").checked,
    });
    button.disabled = false;
    if (!data.ok) return showMessage("mail-msg", data.error, "error");
    renderLists(data);
    fillMail(data.email);
    showMessage("mail-msg", "Correo de prueba enviado y configuración guardada. Comprueba la bandeja de entrada.", "ok");
  });

  provider.addEventListener("change", updateMailHelp);
  passwordType.addEventListener("change", updateMailHelp);
  document.querySelector('.tab-btn[data-tab="settings"]').addEventListener("click", load);
})();
