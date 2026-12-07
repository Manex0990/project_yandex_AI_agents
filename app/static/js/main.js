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

    // 2. Модальное окно просмотра источника (если url == "#" или локальный предпросмотр)
    const sourceModal = document.getElementById("source-modal");
    const closeSourceModal = document.getElementById("close-source-modal");
    const modalSourceUni = document.getElementById("modal-source-uni");
    const modalSourceTitle = document.getElementById("modal-source-title");
    const modalSourceMeta = document.getElementById("modal-source-meta");
    const modalSourceBody = document.getElementById("modal-source-body");

    function openSourcePreview(src) {
        if (!sourceModal || typeof sourceModal.showModal !== "function") {
            return;
        }
        if (modalSourceUni) modalSourceUni.textContent = src.university || "Первоисточник";
        if (modalSourceTitle) modalSourceTitle.textContent = src.document || "Документ приёмной комиссии";
        if (modalSourceMeta) modalSourceMeta.textContent = `Страница документа: ${src.page ?? "не указана"}`;
        if (modalSourceBody) {
            modalSourceBody.textContent = src.snippet
                ? src.snippet
                : `Подтверждённая ссылка на документ «${src.document}» (${src.university}), страница ${src.page}. Полный PDF откроется после подключения корпуса документов.`;
        }
        sourceModal.showModal();
    }

    if (closeSourceModal && sourceModal) {
        closeSourceModal.addEventListener("click", () => sourceModal.close());
        sourceModal.addEventListener("click", (e) => {
            if (e.target === sourceModal) {
                sourceModal.close();
            }
        });
    }

    document.addEventListener("click", (e) => {
        const link = e.target.closest(".source-chip, .source-link");
        if (!link) return;
        const href = link.getAttribute("href");
        if (!href || href === "#") {
            e.preventDefault();
            openSourcePreview({
                university: link.dataset.university,
                document: link.dataset.document,
                page: link.dataset.page,
                snippet: link.dataset.snippet,
            });
        }
    });

    // 2.1. Подтверждение важных действий (двухслойное: диалог в UI, флаг — на сервере)
    function askConfirm(message) {
        const modal = document.getElementById("confirm-modal");
        const messageEl = document.getElementById("confirm-message");
        if (!modal || typeof modal.showModal !== "function") {
            return Promise.resolve(window.confirm(message));
        }
        if (messageEl) {
            messageEl.textContent = message;
        }
        modal.returnValue = "cancel";
        return new Promise((resolve) => {
            modal.addEventListener(
                "close",
                () => resolve(modal.returnValue === "ok"),
                { once: true }
            );
            modal.showModal();
        });
    }

    // 3. Фильтрация программ по категориям шансов (без перезагрузки страницы)
    const filterContainer = document.getElementById("program-filters");
    const programsList = document.getElementById("programs-list");
    const programCounter = document.getElementById("program-counter");
    const emptyFilterState = document.getElementById("programs-filter-empty");

    if (filterContainer && programsList) {
        const filterButtons = filterContainer.querySelectorAll(".filter-pill");
        const programCards = programsList.querySelectorAll(".program-card");

        filterButtons.forEach((btn) => {
            btn.addEventListener("click", () => {
                const selected = btn.dataset.filter || "all";

                filterButtons.forEach((b) => b.classList.toggle("active", b === btn));

                let visibleCount = 0;
                programCards.forEach((card) => {
                    const category = card.dataset.category || "";
                    const isMatch = selected === "all" || category === selected;
                    card.hidden = !isMatch;
                    if (isMatch) {
                        visibleCount += 1;
                    }
                });

                if (programCounter) {
                    programCounter.textContent = `Показано: ${visibleCount}`;
                }
                if (emptyFilterState) {
                    emptyFilterState.hidden = visibleCount > 0;
                }
            });
        });
    }

    // 4. Логика чата и сессий
    const form = document.getElementById("chat-form");
    const input = document.getElementById("message-input");
    const sessionInput = document.getElementById("session-id");
    const messagesDiv = document.getElementById("messages");
    const sourcesDiv = document.getElementById("sources");
    const sendBtn = document.getElementById("send-btn");
    const newChatBtn = document.getElementById("new-chat-btn");
    const newChatSidebar = document.getElementById("new-chat-sidebar");
    const sessionList = document.getElementById("session-list");

    if (!form || !input || !messagesDiv) {
        return;
    }

    function createSourceLink(src, className) {
        const link = document.createElement("a");
        link.href = src.url || "#";
        link.className = className;
        link.dataset.university = src.university || "";
        link.dataset.document = src.document || "";
        link.dataset.page = src.page ?? "";
        link.dataset.snippet = src.snippet || "";
        if (src.url && src.url !== "#") {
            link.target = "_blank";
            link.rel = "noopener noreferrer";
        }
        link.textContent = `${src.university} → ${src.document} → стр. ${src.page}`;
        return link;
    }

    function buildInlineSourcesBlock(sources) {
        const box = document.createElement("div");
        box.className = "message-sources";

        const label = document.createElement("span");
        label.className = "message-sources-label";
        label.textContent = "Источники ответа:";
        box.appendChild(label);

        if (!Array.isArray(sources) || sources.length === 0) {
            const empty = document.createElement("span");
            empty.className = "empty";
            empty.textContent = "Данных нет";
            box.appendChild(empty);
            return box;
        }

        const list = document.createElement("div");
        list.className = "message-sources-list";
        sources.forEach((src) => {
            list.appendChild(createSourceLink(src, "source-chip"));
        });
        box.appendChild(list);
        return box;
    }

    function appendMessage(role, text, extraClass = "", sources = null) {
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

        if (role === "assistant" && !extraClass.includes("typing") && !extraClass.includes("error")) {
            msgWrapper.appendChild(buildInlineSourcesBlock(sources));
        }

        messagesDiv.appendChild(msgWrapper);
        messagesDiv.scrollTop = messagesDiv.scrollHeight;

        return msgWrapper;
    }

    function renderSidebarSources(sources) {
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
            item.appendChild(createSourceLink(src, "source-link"));
            sourcesDiv.appendChild(item);
        });
    }

    function loadSessions() {
        fetch("/chat/sessions")
            .then((r) => (r.ok ? r.json() : { sessions: [] }))
            .then((data) => {
                if (!sessionList) return;
                sessionList.textContent = "";
                const sessions = data.sessions || [];
                if (sessions.length === 0) {
                    const empty = document.createElement("p");
                    empty.className = "empty";
                    empty.textContent = "Данных нет";
                    sessionList.appendChild(empty);
                    return;
                }
                const currentId = sessionInput ? sessionInput.value : "";
                sessions.forEach((s) => {
                    const btn = document.createElement("button");
                    btn.type = "button";
                    btn.className = "session-item";
                    btn.dataset.sessionId = s.id;
                    if (s.id === currentId) {
                        btn.classList.add("active");
                    }

                    const title = document.createElement("span");
                    title.className = "session-title";
                    title.textContent = s.title;
                    btn.appendChild(title);

                    btn.addEventListener("click", () => switchSession(s.id));
                    sessionList.appendChild(btn);
                });
            })
            .catch(() => {});
    }
    function switchSession(sessionId) {
        if (!sessionInput) return;
        sessionInput.value = sessionId;

        if (sessionList) {
            sessionList.querySelectorAll(".session-item").forEach((item) => {
                item.classList.toggle("active", item.dataset.sessionId === sessionId);
            });
        }

        fetch(`/chat?session_id=${encodeURIComponent(sessionId)}`)
            .then((r) => r.text())
            .then((html) => {
                const parser = new DOMParser();
                const doc = parser.parseFromString(html, "text/html");
                const msgElements = doc.querySelectorAll(".messages .message");
                messagesDiv.textContent = "";

                if (msgElements.length === 0) {
                    resetChat(false);
                    return;
                }

                let lastSources = [];
                msgElements.forEach((el) => {
                    const role = el.classList.contains("user") ? "user" : "assistant";
                    const textEl = el.querySelector("p");
                    const chipEls = el.querySelectorAll(".source-chip");
                    const msgSources = Array.from(chipEls).map((chip) => ({
                        university: chip.dataset.university || "",
                        document: chip.dataset.document || "",
                        page: chip.dataset.page || "",
                        snippet: chip.dataset.snippet || "",
                        url: chip.getAttribute("href") || "#",
                    }));
                    if (role === "assistant") {
                        lastSources = msgSources;
                    }
                    if (textEl) {
                        appendMessage(role, textEl.textContent, "", msgSources);
                    }
                });
                renderSidebarSources(lastSources);
            })
            .catch(() => {
                appendMessage("assistant", "Не удалось загрузить историю диалога.", "error");
            });
    }

    function resetChat(clearSession = true) {
        if (clearSession && sessionInput) {
            sessionInput.value = "";
        }
        if (sessionList) {
            sessionList.querySelectorAll(".session-item").forEach((item) => {
                item.classList.remove("active");
            });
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
        renderSidebarSources([]);
        input.focus();
    }

    const NEW_CHAT_CONFIRM =
        "Начать новый диалог? Текущая переписка останется в истории.";

    if (newChatBtn) {
        newChatBtn.addEventListener("click", async () => {
            if (await askConfirm(NEW_CHAT_CONFIRM)) {
                resetChat(true);
            }
        });
    }
    if (newChatSidebar) {
        newChatSidebar.addEventListener("click", async () => {
            if (await askConfirm(NEW_CHAT_CONFIRM)) {
                resetChat(true);
            }
        });
    }

    loadSessions();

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

            let data = {};
            const contentType = response.headers.get("content-type") || "";
            if (contentType.includes("application/json")) {
                data = await response.json();
            }

            typingNode.remove();

            if (!response.ok) {
                appendMessage("assistant", data.error || `Ошибка сервера (${response.status})`, "error");
                return;
            }
            if (sessionInput && !currentSessionId && data.session_id) {
                sessionInput.value = data.session_id;
            }
            const sources = Array.isArray(data.sources) ? data.sources : [];
            const msgNode = appendMessage("assistant", data.reply || "Данных нет", "", sources);

            if (Array.isArray(data.programs) && data.programs.length > 0 && msgNode) {
                const actionWrap = document.createElement("div");
                actionWrap.className = "message-sources";
                const programsLink = document.createElement("a");
                programsLink.href = "/programs";
                programsLink.className = "btn btn-sm btn-pill-outline";
                programsLink.textContent = `Открыть подобранные программы (${data.programs.length})`;
                actionWrap.appendChild(programsLink);
                msgNode.appendChild(actionWrap);
            }

            renderSidebarSources(sources);
            loadSessions();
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
