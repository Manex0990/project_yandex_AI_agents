document.addEventListener("DOMContentLoaded", () => {
    // 1. Переключение светлой и тёмной темы
    const themeToggle = document.getElementById("theme-toggle");
    const themeLabel = document.getElementById("theme-label");

    function updateThemeUI(theme) {
        if (themeLabel) {
            themeLabel.textContent = theme === "dark" ? "Тёмная" : "Светлая";
        }
        if (themeToggle) {
            themeToggle.title = theme === "dark" ? "Включить светлую тему" : "Включить тёмную тему";
        }
    }

    const initialTheme = document.documentElement.getAttribute("data-theme") || "light";
    updateThemeUI(initialTheme);

    if (themeToggle) {
        themeToggle.addEventListener("click", () => {
            const current = document.documentElement.getAttribute("data-theme") || "light";
            const next = current === "dark" ? "light" : "dark";
            document.documentElement.setAttribute("data-theme", next);
            localStorage.setItem("theme", next);
            updateThemeUI(next);
        });
    }

    // 2. Логика чата
    const form = document.getElementById("chat-form");
    const input = document.getElementById("message-input");
    const sessionInput = document.getElementById("session-id");
    const messagesDiv = document.getElementById("messages");
    const sourcesDiv = document.getElementById("sources");
    const sendBtn = document.getElementById("send-btn");
    const newChatBtn = document.getElementById("new-chat-btn");

    if (!form || !input || !messagesDiv) {
        return;
    }

    function appendMessage(role, text, extraClass = "") {
        const emptyState = document.getElementById("chat-empty-state");
        if (emptyState) {
            emptyState.remove();
        }

        const msgWrapper = document.createElement("div");
        msgWrapper.className = `message ${role} ${extraClass}`.trim();

        const meta = document.createElement("div");
        meta.className = "message-meta";
        meta.textContent = role === "user" ? "Вы" : "Ассистент";

        const paragraph = document.createElement("p");
        paragraph.textContent = text;

        msgWrapper.appendChild(meta);
        msgWrapper.appendChild(paragraph);
        messagesDiv.appendChild(msgWrapper);
        messagesDiv.scrollTop = messagesDiv.scrollHeight;

        return msgWrapper;
    }

    function renderSources(sources) {
        if (!sourcesDiv) {
            return;
        }
        sourcesDiv.textContent = "";

        if (!Array.isArray(sources) || sources.length === 0) {
            const empty = document.createElement("p");
            empty.className = "empty";
            empty.textContent = "Данных нет";
            sourcesDiv.appendChild(empty);
            return;
        }

        sources.forEach((src) => {
            const item = document.createElement("div");
            item.className = "source";

            const link = document.createElement("a");
            link.href = src.url || "#";
            link.target = "_blank";
            link.rel = "noopener noreferrer";
            link.textContent = `${src.university} → ${src.document} → стр. ${src.page}`;

            item.appendChild(link);
            sourcesDiv.appendChild(item);
        });
    }

    function resetChat() {
        if (sessionInput) {
            sessionInput.value = "";
        }
        messagesDiv.textContent = "";
        const emptyBox = document.createElement("div");
        emptyBox.id = "chat-empty-state";
        emptyBox.className = "empty-box";

        const emptyIdx = document.createElement("span");
        emptyIdx.className = "empty-index";
        emptyIdx.textContent = "00";

        const emptyText = document.createElement("p");
        emptyText.className = "empty";
        emptyText.textContent = "Начат новый диалог. Задайте первый вопрос ниже.";

        emptyBox.appendChild(emptyIdx);
        emptyBox.appendChild(emptyText);
        messagesDiv.appendChild(emptyBox);
        renderSources([]);
        input.focus();
    }

    if (newChatBtn) {
        newChatBtn.addEventListener("click", resetChat);
    }

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const message = input.value.trim();
        if (!message) {
            return;
        }

        const currentSessionId = sessionInput ? sessionInput.value : "";

        appendMessage("user", message);
        input.value = "";
        input.disabled = true;
        if (sendBtn) {
            sendBtn.disabled = true;
        }

        const typingNode = appendMessage("assistant", "Ассистент печатает...", "typing");

        try {
            const response = await fetch("/chat/send", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    message: message,
                    session_id: currentSessionId || null,
                }),
            });

            const data = await response.json();
            typingNode.remove();

            if (!response.ok) {
                appendMessage("assistant", data.error || "Ошибка обработки запроса", "error");
                return;
            }

            if (sessionInput && !currentSessionId && data.session_id) {
                sessionInput.value = data.session_id;
            }

            appendMessage("assistant", data.reply || "Данных нет");
            renderSources(data.sources);
        } catch (_err) {
            typingNode.remove();
            appendMessage("assistant", "Не удалось связаться с сервером. Проверьте соединение.", "error");
        } finally {
            input.disabled = false;
            if (sendBtn) {
                sendBtn.disabled = false;
            }
            input.focus();
        }
    });
});