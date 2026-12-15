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

    // 2.2. Подтверждённая запись: диалог в UI + обязательный флаг в запросе (ТЗ 3-2, D-10)
    async function postConfirmed(endpoint, payload, message) {
        if (!(await askConfirm(message))) {
            return { ok: false, status: 0, data: { error: "cancelled" } };
        }
        const response = await fetch(endpoint, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...payload, confirmed: true }),
        });
        let data = {};
        const contentType = response.headers.get("content-type") || "";
        if (contentType.includes("application/json")) {
            data = await response.json();
        }
        return { ok: response.ok, status: response.status, data };
    }

    // 2.3. Портфель: сохранение и удаление только после подтверждения
    const savePortfolioBtn = document.getElementById("save-portfolio-btn");
    const deletePortfolioBtn = document.getElementById("delete-portfolio-btn");
    const portfolioStatus = document.getElementById("portfolio-status");

    function setPortfolioStatus(text, isError = false) {
        if (!portfolioStatus) return;
        portfolioStatus.textContent = text;
        portfolioStatus.hidden = false;
        portfolioStatus.classList.toggle("status-error", isError);
    }

    function portfolioPayload() {
        const node = document.getElementById("portfolio-data");
        if (!node) return {};
        try {
            return JSON.parse(node.textContent || "{}");
        } catch (_err) {
            return {};
        }
    }

    function createInput(className, placeholder, type, attrs) {
        const input = document.createElement("input");
        input.type = type;
        input.className = className;
        input.placeholder = placeholder;
        Object.entries(attrs || {}).forEach(([key, value]) => {
            input.setAttribute(key, value);
        });
        return input;
    }

    function createRemoveButton(label) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-sm btn-pill-outline remove-row";
        btn.setAttribute("aria-label", label);
        btn.textContent = "−";
        btn.addEventListener("click", () => {
            const row = btn.closest(".form-row");
            if (row) row.remove();
        });
        return btn;
    }

    function egeSubjectOptions() {
        const node = document.getElementById("ege-subject-options");
        if (!node) return [];
        try {
            const options = JSON.parse(node.textContent || "[]");
            return Array.isArray(options) ? options : [];
        } catch (_err) {
            return [];
        }
    }

    function makeEgeRow() {
        const row = document.createElement("div");
        row.className = "form-row";
        row.dataset.egeRow = "";
        const select = document.createElement("select");
        select.className = "ege-subject";
        select.setAttribute("aria-label", "Предмет ЕГЭ");
        egeSubjectOptions().forEach((option) => {
            const opt = document.createElement("option");
            opt.value = option;
            opt.textContent = option;
            select.appendChild(opt);
        });
        row.appendChild(select);
        row.appendChild(
            createInput("ege-score", "Балл", "number", {
                min: "0",
                max: "100",
                "aria-label": "Балл ЕГЭ",
            })
        );
        row.appendChild(createRemoveButton("Удалить предмет"));
        return row;
    }

    function makeAchievementRow() {
        const row = document.createElement("div");
        row.className = "form-row";
        row.dataset.achievementRow = "";
        row.appendChild(
            createInput("achievement-text", "Например: аттестат с отличием", "text", {
                "aria-label": "Индивидуальное достижение",
            })
        );
        row.appendChild(createRemoveButton("Удалить достижение"));
        return row;
    }

    function makeOlympiadRow() {
        const row = document.createElement("div");
        row.className = "form-row";
        row.dataset.olympiadRow = "";
        row.appendChild(
            createInput("olympiad-name", "Название", "text", {
                "aria-label": "Название олимпиады",
            })
        );
        row.appendChild(
            createInput("olympiad-result", "Результат", "text", {
                "aria-label": "Результат олимпиады",
            })
        );
        row.appendChild(createRemoveButton("Удалить олимпиаду"));
        return row;
    }

    function collectPortfolio() {
        const base = portfolioPayload();
        const ege = {};
        document.querySelectorAll("[data-ege-row]").forEach((row) => {
            const subjectEl = row.querySelector(".ege-subject");
            const scoreEl = row.querySelector(".ege-score");
            const subject = (subjectEl ? subjectEl.value : "").trim();
            const scoreRaw = (scoreEl ? scoreEl.value : "").trim();
            if (!subject || scoreRaw === "") return;
            const score = Number.parseInt(scoreRaw, 10);
            if (Number.isNaN(score)) return;
            ege[subject] = Math.max(0, Math.min(100, score));
        });
        const achievements = [];
        document.querySelectorAll("[data-achievement-row]").forEach((row) => {
            const textEl = row.querySelector(".achievement-text");
            const text = (textEl ? textEl.value : "").trim();
            if (text) achievements.push(text);
        });
        const olympiads = [];
        document.querySelectorAll("[data-olympiad-row]").forEach((row) => {
            const nameEl = row.querySelector(".olympiad-name");
            const resultEl = row.querySelector(".olympiad-result");
            const name = (nameEl ? nameEl.value : "").trim();
            const result = (resultEl ? resultEl.value : "").trim();
            if (name && result) olympiads.push({ name, result });
        });
        const cityEl = document.getElementById("portfolio-city");
        const directionEl = document.getElementById("portfolio-direction");
        const budgetEl = document.getElementById("portfolio-budget");
        return {
            ...base,
            ege_scores: ege,
            individual_achievements: achievements,
            olympiads,
            city: (cityEl ? cityEl.value : "").trim(),
            direction: (directionEl ? directionEl.value : "").trim(),
            budget: budgetEl ? budgetEl.value !== "both" : true,
        };
    }

    const addEgeRowBtn = document.getElementById("add-ege-row");
    if (addEgeRowBtn) {
        addEgeRowBtn.addEventListener("click", () => {
            const rows = document.getElementById("ege-rows");
            if (rows) rows.appendChild(makeEgeRow());
        });
    }
    const addOlympiadRowBtn = document.getElementById("add-olympiad-row");
    if (addOlympiadRowBtn) {
        addOlympiadRowBtn.addEventListener("click", () => {
            const rows = document.getElementById("olympiad-rows");
            if (rows) rows.appendChild(makeOlympiadRow());
        });
    }
    const addAchievementRowBtn = document.getElementById("add-achievement-row");
    if (addAchievementRowBtn) {
        addAchievementRowBtn.addEventListener("click", () => {
            const rows = document.getElementById("achievement-rows");
            if (rows) rows.appendChild(makeAchievementRow());
        });
    }
    document.querySelectorAll(".remove-row").forEach((btn) => {
        btn.addEventListener("click", () => {
            const row = btn.closest(".form-row");
            if (row) row.remove();
        });
    });

    if (savePortfolioBtn) {
        savePortfolioBtn.addEventListener("click", async () => {
            const result = await postConfirmed(
                savePortfolioBtn.dataset.endpoint || "/portfolio",
                { portfolio: collectPortfolio(), actor: "web" },
                "Сохранить портфель? Данные профиля будут записаны на сервере."
            );
            if (result.status === 0) return;
            if (result.ok) {
                setPortfolioStatus("Портфель сохранён.");
                window.location.reload();
            } else {
                setPortfolioStatus(
                    result.data.error || `Не удалось сохранить (${result.status}).`,
                    true
                );
            }
        });
    }

    if (deletePortfolioBtn) {
        deletePortfolioBtn.addEventListener("click", async () => {
            const result = await postConfirmed(
                deletePortfolioBtn.dataset.endpoint || "/portfolio/delete",
                { actor: "web" },
                "Удалить портфель? Это действие необратимо."
            );
            if (result.status === 0) return;
            if (result.ok) {
                setPortfolioStatus("Портфель удалён.");
            } else {
                setPortfolioStatus(
                    result.data.error || `Не удалось удалить (${result.status}).`,
                    true
                );
            }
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
        updateClearButton();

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
        updateClearButton();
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

    const clearDialogBtn = document.getElementById("clear-dialog-btn");

    function updateClearButton() {
        if (!clearDialogBtn) return;
        clearDialogBtn.disabled = !(sessionInput && sessionInput.value);
    }

    if (clearDialogBtn) {
        clearDialogBtn.addEventListener("click", async () => {
            const currentSessionId = sessionInput ? sessionInput.value : "";
            if (!currentSessionId) {
                return;
            }
            const result = await postConfirmed(
                clearDialogBtn.dataset.endpoint || "/chat/dialog/delete",
                { session_id: currentSessionId, actor: "web" },
                "Очистить текущий диалог? Это действие необратимо."
            );
            if (result.status === 0) return;
            if (result.ok) {
                resetChat(true);
                loadSessions();
            } else {
                appendMessage(
                    "assistant",
                    result.data.error || `Не удалось очистить диалог (${result.status}).`,
                    "error"
                );
            }
        });
    }
    updateClearButton();

    loadSessions();

    function buildProgramsTable(programTable) {
        const columns = programTable.columns || [
            "Программа",
            "Вуз",
            "Балл",
            "Шанс",
        ];
        const rows = programTable.rows || [];
        const table = document.createElement("table");
        table.className = "chat-programs";
        const headRow = table.createTHead().insertRow();
        columns.forEach((title) => {
            const th = document.createElement("th");
            th.textContent = title;
            headRow.appendChild(th);
        });
        const body = table.createTBody();
        rows.forEach((row) => {
            const tr = body.insertRow();
            row.forEach((value) => {
                const td = tr.insertCell();
                td.textContent = value === "" || value === null || value === undefined ? "—" : value;
            });
        });
        return table;
    }

    function buildReplySource(rawReply) {
        const box = document.createElement("details");
        box.className = "reply-source";
        const summary = document.createElement("summary");
        summary.textContent = "Полный ответ модели (файл обмена)";
        const pre = document.createElement("pre");
        pre.textContent = rawReply;
        box.appendChild(summary);
        box.appendChild(pre);
        return box;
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
        const processDetails = document.createElement("details");
        processDetails.className = "process-card";
        processDetails.open = true;
        const processSummary = document.createElement("summary");
        processSummary.className = "process-head";
        processSummary.textContent = "Процесс подбора…";
        const processLog = document.createElement("div");
        processLog.className = "process-log";
        processDetails.appendChild(processSummary);
        processDetails.appendChild(processLog);
        messagesDiv.appendChild(processDetails);

        let activeStreamEl = null;
        let activeAgent = "";
        let finalData = null;
        let lastError = null;

        function finalizeAssistant(errorMessage) {
            processSummary.textContent = errorMessage
                ? "Процесс прерван с ошибкой"
                : "Процесс подбора (завершён)";
            processDetails.open = false;
            if (errorMessage) {
                appendMessage("assistant", errorMessage, "error");
                return;
            }
            const sources = Array.isArray(finalData?.sources) ? finalData.sources : [];
            const programTable = finalData?.programs || {};
            const programRows = Array.isArray(programTable.rows) ? programTable.rows : [];
            const resultNode = appendMessage(
                "assistant",
                finalData?.reply || "Данных нет",
                "",
                sources
            );
            const answerText = finalData?.answer_text || "";
            if (answerText) {
                resultNode.querySelector("p").textContent = answerText;
            }
            if (programRows.length > 0 && !answerText) {
                resultNode.querySelector("p").textContent = "Подобранные программы:";
                resultNode.insertBefore(
                    buildProgramsTable(programTable),
                    resultNode.querySelector(".message-sources")
                );
                resultNode.appendChild(buildReplySource(finalData.reply));
            } else if (answerText) {
                resultNode.appendChild(buildReplySource(finalData.reply));
            }
            const alsoTable = finalData?.also_considered;
            const alsoRows = Array.isArray(alsoTable?.rows) ? alsoTable.rows : [];
            if (alsoRows.length > 0) {
                const alsoLead = document.createElement("p");
                alsoLead.textContent = "Можете также рассмотреть:";
                resultNode.insertBefore(alsoLead, resultNode.querySelector(".message-sources"));
                resultNode.insertBefore(
                    buildProgramsTable(alsoTable),
                    resultNode.querySelector(".message-sources")
                );
            }
            renderSidebarSources(sources);
        }

        function handleStreamEvent(event) {
            if (event.event === "session") {
                if (sessionInput && !currentSessionId && event.session_id) {
                    sessionInput.value = event.session_id;
                    updateClearButton();
                }
                return;
            }
            if (event.event === "status") {
                const step = document.createElement("div");
                step.className = "process-step";
                step.textContent = `${event.agent}: ${event.text}`;
                processLog.appendChild(step);
                activeAgent = event.agent;
                activeStreamEl = document.createElement("div");
                activeStreamEl.className = "process-stream";
                processLog.appendChild(activeStreamEl);
                processLog.scrollTop = processLog.scrollHeight;
                return;
            }
            if (event.event === "delta") {
                if (activeStreamEl && event.agent === activeAgent) {
                    activeStreamEl.textContent += event.text;
                    processLog.scrollTop = processLog.scrollHeight;
                }
                return;
            }
            if (event.event === "error") {
                lastError = event.text;
                const step = document.createElement("div");
                step.className = "process-step process-error";
                step.textContent = `Ошибка: ${event.text}`;
                processLog.appendChild(step);
                return;
            }
            if (event.event === "final") {
                finalData = event;
            }
        }

        try {
            const response = await fetch("/chat/send", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify({
                    message: message,
                    session_id: currentSessionId || null,
                    stream: true,
                }),
            });

            const contentType = response.headers.get("content-type") || "";
            if (!contentType.includes("text/event-stream")) {
                // Сервер ответил обычным JSON (старый процесс или ошибка валидации) —
                // рендерим ответ без стрима, чтобы чат работал в любом случае.
                const data = contentType.includes("application/json")
                    ? await response.json()
                    : {};
                if (!response.ok) {
                    appendMessage("assistant", data.error || `Ошибка сервера (${response.status})`, "error");
                    return;
                }
                const sources = Array.isArray(data.sources) ? data.sources : [];
                const programs = Array.isArray(data.programs) ? data.programs : [];
                const resultNode = appendMessage("assistant", data.reply || "Данных нет", "", sources);
                if (programs.length > 0) {
                    resultNode.querySelector("p").textContent = "Подобранные программы:";
                    resultNode.insertBefore(
                        buildProgramsTable(programs),
                        resultNode.querySelector(".message-sources")
                    );
                    resultNode.appendChild(buildReplySource(data.reply));
                }
                renderSidebarSources(sources);
                loadSessions();
                return;
            }

            const reader = response.body.getReader();
            const decoder = new TextDecoder();
            let buffer = "";
            while (true) {
                const { value, done } = await reader.read();
                if (done) break;
                buffer += decoder.decode(value, { stream: true });
                let index;
                while ((index = buffer.indexOf("\n\n")) !== -1) {
                    const rawEvent = buffer.slice(0, index);
                    buffer = buffer.slice(index + 2);
                    const dataLine = rawEvent
                        .split("\n")
                        .find((line) => line.startsWith("data: "));
                    if (!dataLine) continue;
                    try {
                        handleStreamEvent(JSON.parse(dataLine.slice(6)));
                    } catch (_parseErr) {
                        /* неполный JSON-чанк игнорируется */
                    }
                }
            }
        } catch (_err) {
            finalizeAssistant(
                "Не удалось связаться с сервером"
                + (_err && _err.message ? ` (${_err.message})` : "")
                + ". Проверьте соединение."
            );
            input.disabled = false;
            if (sendBtn) sendBtn.disabled = false;
            input.focus();
            return;
        }

        finalizeAssistant(
            lastError
                ? `Ошибка оркестратора: ${lastError}`
                : finalData
                    ? null
                    : "Стрим завершился без финального ответа — ответ ассистента не получен."
        );
        loadSessions();
        input.disabled = false;
        if (sendBtn) {
            sendBtn.disabled = false;
        }
        input.focus();
    });
});
