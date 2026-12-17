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
        if (modalSourceMeta) modalSourceMeta.textContent = `Место в документе — ${src.page || "не указано"}`;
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
            createInput("olympiad-profile", "Предмет", "text", {
                "aria-label": "Предмет олимпиады",
                required: "required",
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

    function addCities() {
        const input = document.getElementById("portfolio-city");
        const selected = document.getElementById("selected-cities");
        const key = name => name.toLowerCase().replaceAll("ё", "е");
        const names = new Set(Array.from(selected.children, item => key(item.dataset.city)));
        const catalog = Array.from(input.list.options, option => option.value);
        for (const part of input.value.split(/[,;]/)) {
            const name = part.trim().replace(/\s+/g, " ");
            if (!name || names.has(key(name))) continue;
            const city = catalog.find(option => key(option) === key(name)) || name;
            const button = document.createElement("button");
            button.type = "button";
            button.className = "city-choice";
            button.dataset.city = city;
            button.setAttribute("aria-label", "Убрать город " + city);
            button.textContent = city;
            const remove = document.createElement("span");
            remove.setAttribute("aria-hidden", "true");
            remove.textContent = "×";
            button.append(remove);
            selected.append(button);
            names.add(key(city));
        }
        input.value = "";
        return Array.from(selected.children, item => item.dataset.city);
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
            const saved = base.olympiads?.[row.dataset.originalIndex];
            const profile = row.querySelector(".olympiad-profile").value.trim();
            const unchanged = saved && saved.name === name && saved.profile === profile;
            olympiads.push({ ...(unchanged ? saved : {}), name, profile, result });
        });
        const cities = addCities();
        const directionEl = document.getElementById("portfolio-direction");
        const funding = document.getElementById("portfolio-budget")?.value || "budget";
        return {
            ...base,
            ege_scores: ege,
            individual_achievements: achievements,
            olympiads,
            cities,
            city: cities[0] || "",
            direction: (directionEl ? directionEl.value : "").trim(),
            budget: funding === "budget",
            funding_preferences: funding === "both" ? ["budget", "paid"] : [funding],
        };
    }

    const portfolioEditor = document.getElementById("portfolio-editor");
    if (portfolioEditor) {
        const fields = document.getElementById("portfolio-fields");
        const edit = document.getElementById("edit-portfolio-btn");
        const cancel = document.getElementById("cancel-portfolio-btn");
        const initial = fields.cloneNode(true);
        edit?.addEventListener("click", () => {
            portfolioEditor.dataset.mode = "edit";
            fields.querySelector("select, input")?.focus({ preventScroll: true });
        });
        cancel?.addEventListener("click", () => {
            fields.replaceChildren(...initial.cloneNode(true).children);
            portfolioEditor.dataset.mode = "view";
            portfolioStatus.hidden = true;
            edit.focus({ preventScroll: true });
        });
        const rows = new Map([
            ["add-ege-row", ["ege-rows", makeEgeRow]],
            ["add-olympiad-row", ["olympiad-rows", makeOlympiadRow]],
            ["add-achievement-row", ["achievement-rows", makeAchievementRow]],
        ]);
        fields.addEventListener("keydown", event => {
            if (event.target.id === "portfolio-city" && event.key === "Enter" && !event.isComposing) {
                event.preventDefault();
                addCities();
            }
        });
        fields.addEventListener("click", (event) => {
            const button = event.target.closest("button");
            if (!button) return;
            if (button.id === "add-city" || button.classList.contains("city-choice")) {
                if (button.id === "add-city") addCities();
                else button.remove();
                document.getElementById("portfolio-city").focus();
            } else if (button.classList.contains("remove-row")) {
                button.closest(".form-row")?.remove();
            } else if (rows.has(button.id)) {
                const [container, create] = rows.get(button.id);
                const row = create();
                document.getElementById(container).appendChild(row);
                row.querySelector("input, select").focus();
            }
        });
    }

    if (savePortfolioBtn) {
        savePortfolioBtn.addEventListener("click", async () => {
            for (const field of document.querySelectorAll("[data-olympiad-row] input")) {
                if (!field.value.trim()) {
                    setPortfolioStatus("Укажите название, предмет и результат олимпиады.", true);
                    field.focus();
                    return;
                }
            }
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
                window.location.reload();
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

    // В пределах вкладки запоминаем только идентификатор, без текста сообщений.
    const chatLinks = document.querySelectorAll('.site-header a[href="/chat"]');
    function chatUrl(id) {
        return id ? "/chat?session_id=" + encodeURIComponent(id) : "/chat";
    }
    function syncChatLinks() {
        const id = sessionInput ? sessionInput.value : sessionStorage.getItem("activeDialog");
        chatLinks.forEach(link => { link.href = chatUrl(id); });
    }
    function setDialog(id) {
        sessionInput.value = id;
        if (id) sessionStorage.setItem("activeDialog", id);
        else sessionStorage.removeItem("activeDialog");
        history.replaceState(history.state, "", chatUrl(id));
        syncChatLinks();
    }
    window.addEventListener("pageshow", syncChatLinks);
    if (!form || !input || !messagesDiv) {
        syncChatLinks();
        return;
    }
    setDialog(sessionInput.value);

    function welcome() {
        messagesDiv.replaceChildren(document.getElementById("welcome-template").content.cloneNode(true));
    }

    function resizeInput() {
        input.style.height = "auto";
        input.style.height = input.scrollHeight + "px";
    }

    if (!messagesDiv.childElementCount) welcome();
    else messagesDiv.scrollTop = messagesDiv.scrollHeight;
    messagesDiv.addEventListener("click", (event) => {
        const starter = event.target.closest(".starter");
        if (!starter || input.disabled) return;
        input.value = starter.querySelector("span").textContent;
        resizeInput();
        input.focus();
    });
    input.addEventListener("input", resizeInput);
    input.addEventListener("keydown", (event) => {
        if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            form.requestSubmit();
        }
    });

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
        link.textContent = `${src.university} → ${src.document} → ${src.page}`;
        return link;
    }

    function buildInlineSourcesBlock(sources) {
        const box = document.createElement("div");
        box.className = "message-sources";

        const label = document.createElement("span");
        label.className = "message-sources-label";
        label.textContent = "Источники";
        box.appendChild(label);

        const list = document.createElement("div");
        list.className = "message-sources-list";
        sources.forEach((src) => {
            list.appendChild(createSourceLink(src, "source-chip"));
        });
        box.appendChild(list);
        return box;
    }

    function replyBlock(block) {
        if (!block.rows) {
            const paragraph = document.createElement("p");
            paragraph.textContent = block.text;
            return paragraph;
        }
        const wrapper = document.createElement("div");
        wrapper.className = "reply-table";
        wrapper.tabIndex = 0;
        wrapper.setAttribute("role", "region");
        wrapper.setAttribute("aria-label", "Подбор программ");
        const table = document.createElement("table");
        table.className = "chat-programs";
        const head = table.createTHead().insertRow();
        for (const column of block.columns) {
            const th = document.createElement("th");
            th.scope = "col";
            th.textContent = column;
            head.appendChild(th);
        }
        const body = table.createTBody();
        for (const cells of block.rows) {
            const row = body.insertRow();
            for (const value of cells) row.insertCell().textContent = value;
        }
        wrapper.appendChild(table);
        return wrapper;
    }

    function appendMessage(role, text, extraClass = "", sources = null, blocks = null) {
        const emptyState = document.getElementById("chat-empty-state");
        if (emptyState) {
            emptyState.remove();
        }

        const msgWrapper = document.createElement("div");
        msgWrapper.className = `message ${role} ${extraClass}`.trim();

        const meta = document.createElement("div");
        meta.className = "message-meta";
        meta.textContent = role === "user" ? "Вы" : "Ассистент";

        msgWrapper.appendChild(meta);
        for (const block of blocks || [{ text }]) msgWrapper.appendChild(replyBlock(block));

        if (role === "assistant" && sources?.length) {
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
            empty.textContent = "Здесь появятся документы, на которые опирается ответ.";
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
                    empty.textContent = "Здесь сохранятся ваши диалоги.";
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
        setDialog(sessionId);
        updateClearButton();

        if (sessionList) {
            sessionList.querySelectorAll(".session-item").forEach((item) => {
                item.classList.toggle("active", item.dataset.sessionId === sessionId);
            });
        }

        fetch(chatUrl(sessionId))
            .then((r) => {
                if (!r.ok) throw new Error("Не удалось открыть диалог");
                return r.text();
            })
            .then((html) => {
                const parser = new DOMParser();
                const doc = parser.parseFromString(html, "text/html");
                const msgElements = doc.querySelectorAll(".messages .message");
                if (sessionInput.value !== sessionId) return;
                if (!msgElements.length) {
                    resetChat(false);
                    return;
                }
                // Переносим весь ответ вместе с таблицами, абзацами и источниками.
                messagesDiv.replaceChildren(...msgElements);
                const sidebar = doc.getElementById("sources");
                if (sidebar && sourcesDiv) sourcesDiv.replaceChildren(...sidebar.childNodes);
                messagesDiv.scrollTop = messagesDiv.scrollHeight;
            })
            .catch(() => {
                if (sessionInput.value === sessionId) {
                    appendMessage("assistant", "Не удалось загрузить историю диалога.", "error");
                }
            });
    }

    function resetChat(clearSession = true) {
        if (clearSession && sessionInput) {
            setDialog("");
        }
        if (sessionList) {
            sessionList.querySelectorAll(".session-item").forEach((item) => {
                item.classList.remove("active");
            });
        }
        welcome();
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
        clearDialogBtn.disabled = input.disabled || !(sessionInput && sessionInput.value);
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

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const message = input.value.trim();
        if (!message || input.disabled) {
            return;
        }
        const currentSessionId = sessionInput ? sessionInput.value : "";
        appendMessage("user", message, "is-new");
        input.value = "";
        resizeInput();
        form.classList.add("sending");
        input.disabled = true;
        sessionList.inert = true;
        newChatBtn.disabled = true;
        if (sendBtn) {
            sendBtn.disabled = true;
        }
        const processDetails = document.createElement("details");
        updateClearButton();
        processDetails.className = "process-card thinking";
        const processSummary = document.createElement("summary");
        processSummary.className = "process-head";
        processSummary.textContent = "Готовлю ответ…";
        const processLog = document.createElement("div");
        processLog.className = "process-log";
        processDetails.appendChild(processSummary);
        processDetails.appendChild(processLog);
        messagesDiv.appendChild(processDetails);

        messagesDiv.scrollTop = messagesDiv.scrollHeight;
        let finalData = null;
        let lastError = null;

        function finalizeAssistant(errorMessage) {
            processDetails.classList.remove("thinking");
            processSummary.textContent = errorMessage
                ? "Процесс прерван с ошибкой"
                : "Как подготовлен ответ";
            processDetails.open = false;
            if (errorMessage) {
                appendMessage("assistant", errorMessage, "error");
                return;
            }
            const sources = Array.isArray(finalData?.sources) ? finalData.sources : [];
            const answer = appendMessage("assistant", finalData.reply || "Данных нет", "is-new", sources, finalData.blocks);
            if (answer.offsetHeight > messagesDiv.clientHeight) {
                messagesDiv.scrollTop -= answer.offsetHeight - messagesDiv.clientHeight + 12;
            }
            renderSidebarSources(sources);
        }

        function handleStreamEvent(event) {
            if (event.event === "session") {
                if (sessionInput && event.session_id) {
                    setDialog(event.session_id);
                    updateClearButton();
                }
                return;
            }
            if (event.event === "status") {
                const step = document.createElement("div");
                step.className = "process-step";
                step.textContent = `${event.agent}: ${event.text}`;
                processLog.appendChild(step);
                processSummary.textContent = step.textContent;
                processLog.scrollTop = processLog.scrollHeight;
                return;
            }
            // В потоке могут быть непроверенные ссылки. Показываем только итоговый текст.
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
                if (response.ok) {
                    handleStreamEvent({ event: "session", session_id: data.session_id });
                    finalData = data;
                } else {
                    lastError = data.error || `Ошибка сервера (${response.status})`;
                }
            } else {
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
            }
        } catch (_err) {
            lastError = "Не удалось связаться с сервером. Проверьте соединение.";
        }

        finalizeAssistant(lastError || (finalData ? null : "Ответ не получен. Попробуйте ещё раз."));
        loadSessions();
        input.disabled = false;
        form.classList.remove("sending");
        sessionList.inert = false;
        newChatBtn.disabled = false;
        updateClearButton();
        if (sendBtn) {
            sendBtn.disabled = false;
        }
        input.focus({ preventScroll: true });
    });
});
