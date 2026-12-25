const schedulerState = {
    monthIndex: new Date().getMonth(),
    year: new Date().getFullYear(),
    currentView: "month",
    weekStartDay: new Date().getDate(),
    baseEvents: [],
    addedEvents: [],
    parsedRecommendations: []
};

let equipmentProfiles = {};

let equipmentList = [];

// Same origin when the backend serves this page at /app, else the local dev backend.
const API_BASE = window.location.pathname.startsWith("/app/") ? "" : "http://127.0.0.1:8000";
const API_ROUTES = {
    chat: "/chat",
    equipmentProfiles: "/api/v1/equipment/profiles",
    equipmentList: "/api/v1/equipment/list",
    schedulerEvents: "/api/v1/scheduler/events",
    bulkEvents: "/api/v1/scheduler/events/bulk",
    updateEvent: "/api/v1/scheduler/events"
};

const WEEKDAY_LABELS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const WEEKDAY_SHORT = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const MONTH_LABELS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const WEEK_START_HOUR = 7;
const WEEK_END_HOUR = 20;
const WEEK_PX_PER_HOUR = 64;

function getMonthName(monthIndex) {
    return MONTH_LABELS[monthIndex] || "Unknown";
}

function getTodayDate() {
    const today = new Date();
    return {
        year: today.getFullYear(),
        month: today.getMonth(),
        day: today.getDate()
    };
}

function isDateInPast(year, month, day) {
    const today = getTodayDate();
    const dateTime = new Date(year, month, day).getTime();
    const todayTime = new Date(today.year, today.month, today.day).getTime();
    return dateTime < todayTime;
}

function isDateToday(year, month, day) {
    const today = getTodayDate();
    return year === today.year && month === today.month && day === today.day;
}

function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
}

// Adds the API key, asking for it once per tab if the server requires one.
async function apiFetch(url, options = {}) {
    const send = () => {
        const key = sessionStorage.getItem("maintenance-api-key");
        return fetch(url, { ...options, headers: { ...options.headers, ...(key ? { "X-API-Key": key } : {}) } });
    };
    const usedKey = sessionStorage.getItem("maintenance-api-key");
    const response = await send();
    if (response.status !== 401) {
        return response;
    }
    if (sessionStorage.getItem("maintenance-api-key") === usedKey) {
        const entered = window.prompt("Enter your API key to continue");
        if (!entered) {
            return response;
        }
        sessionStorage.setItem("maintenance-api-key", entered.trim());
    }
    return send();
}

async function fetchJson(url, options = {}) {
    const response = await apiFetch(url, options);
    if (!response.ok) {
        throw new Error(`Request failed: ${response.status}`);
    }
    return response.json();
}

async function loadEquipmentProfiles() {
    try {
        const payload = await fetchJson(`${API_BASE}${API_ROUTES.equipmentProfiles}`);
        if (payload && payload.profiles && typeof payload.profiles === "object") {
            equipmentProfiles = payload.profiles;
        }
    } catch (_error) {
        equipmentProfiles = {};
    }
}

async function loadEquipmentList() {
    try {
        const payload = await fetchJson(`${API_BASE}${API_ROUTES.equipmentList}`);
        if (payload && Array.isArray(payload.equipment) && payload.equipment.length) {
            equipmentList = payload.equipment;
            return;
        }
    } catch (_error) {
        equipmentList = [];
        return;
    }

    equipmentList = [];
}

function renderSchedulerEquipmentFilter() {
    const menu = document.getElementById("multiSelectMenu");
    if (!menu) {
        return;
    }

    const names = equipmentList.length ? equipmentList : Object.keys(equipmentProfiles);
    menu.innerHTML = names
        .map((name, index) => `<label><input type="checkbox" value="${escapeHtml(name)}" ${index < 2 ? "checked" : ""} />${escapeHtml(name)}</label>`)
        .join("");
}

async function loadSchedulerEvents() {
    try {
        const month = schedulerState.monthIndex + 1;
        const payload = await fetchJson(`${API_BASE}${API_ROUTES.schedulerEvents}?year=${schedulerState.year}&month=${month}`);
        if (payload && Array.isArray(payload.events)) {
            schedulerState.baseEvents = payload.events;
            schedulerState.addedEvents = [];
            return;
        }
    } catch (_error) {
        schedulerState.baseEvents = [];
    }
}

async function fetchChatResponse(query, selectedEquipment) {
    try {
        const payload = await fetchJson(`${API_BASE}${API_ROUTES.chat}`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                query,
                selectedEquipment,
                year: schedulerState.year,
                month: schedulerState.monthIndex + 1,
                weekStartDay: schedulerState.weekStartDay
            })
        });

        if (payload && typeof payload.response === "string" && payload.response.trim()) {
            return {
                response: payload.response,
                recommendations: Array.isArray(payload.recommendations) ? payload.recommendations : [],
                sources: Array.isArray(payload.sources) ? payload.sources : []
            };
        }
    } catch (_error) {
        // Keep UI responsive even if chat API is temporarily unavailable.
    }

    return null;
}

async function addToCalendar(items) {
    if (!items.length) {
        return { success: true };
    }

    try {
        const response = await apiFetch(`${API_BASE}${API_ROUTES.bulkEvents}`, {
            method: "POST",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                year: schedulerState.year,
                month: schedulerState.monthIndex + 1,
                items
            })
        });

        const payload = await response.json();

        if (!response.ok) {
            const errorMsg = payload.detail || payload.error || "Unknown error";
            return { success: false, error: errorMsg };
        }

        if (payload && Array.isArray(payload.created)) {
            await loadSchedulerEvents();
            renderCalendar();
            return { success: true };
        }
    } catch (_error) {
        return { success: false, error: "Network error" };
    }

    return { success: false, error: "Unknown error" };
}

async function updateEvent(eventId, year, month, equipment, day, time, durationMins) {
    try {
        const response = await apiFetch(`${API_BASE}${API_ROUTES.updateEvent}/${eventId}?year=${year}&month=${month}`, {
            method: "PUT",
            headers: {
                "Content-Type": "application/json"
            },
            body: JSON.stringify({
                id: eventId,
                equipment,
                day,
                time,
                durationMins
            })
        });

        const payload = await response.json();

        if (!response.ok) {
            const errorMsg = payload.detail || payload.error || "Unknown error";
            return { success: false, error: errorMsg };
        }

        if (payload && payload.id) {
            await loadSchedulerEvents();
            renderCalendar();
            return { success: true };
        }
    } catch (_error) {
        return { success: false, error: "Network error" };
    }

    return { success: false, error: "Unknown error" };
}

function getPreferredTheme() {
    const saved = localStorage.getItem("maintenance-theme");
    if (saved === "light" || saved === "dark") {
        return saved;
    }
    return "dark";
}

function applyTheme(theme) {
    document.body.setAttribute("data-theme", theme);
    const toggles = document.querySelectorAll("[data-theme-toggle]");
    toggles.forEach((toggle) => {
        toggle.textContent = theme === "dark" ? "Light Mode" : "Dark Mode";
        toggle.setAttribute("aria-pressed", theme === "light" ? "true" : "false");
    });
}

function bindThemeToggle() {
    const toggles = document.querySelectorAll("[data-theme-toggle]");
    toggles.forEach((toggle) => {
        toggle.addEventListener("click", () => {
            const current = document.body.getAttribute("data-theme") || "dark";
            const next = current === "dark" ? "light" : "dark";
            localStorage.setItem("maintenance-theme", next);
            applyTheme(next);
        });
    });
}

function createElement(tag, className, text) {
    const el = document.createElement(tag);
    if (className) {
        el.className = className;
    }
    if (typeof text === "string") {
        el.textContent = text;
    }
    return el;
}

function getAllEvents() {
    return [...schedulerState.baseEvents, ...schedulerState.addedEvents];
}

function getDaysInCurrentMonth() {
    return new Date(schedulerState.year, schedulerState.monthIndex + 1, 0).getDate();
}

function parseTimeToMinutes(timeText) {
    const match = /^([01]?\d|2[0-3]):([0-5]\d)$/.exec(timeText || "");
    if (!match) {
        return WEEK_START_HOUR * 60;
    }
    return Number(match[1]) * 60 + Number(match[2]);
}

function toDisplayTime(minutes) {
    const hour24 = Math.floor(minutes / 60);
    const mins = minutes % 60;
    const period = hour24 >= 12 ? "PM" : "AM";
    const hour12 = hour24 % 12 || 12;
    return `${hour12}:${String(mins).padStart(2, "0")} ${period}`;
}

function formatEventRange(event) {
    const start = parseTimeToMinutes(event.time || "08:00");
    const end = start + (event.durationMins || 90);
    return `${toDisplayTime(start)} - ${toDisplayTime(end)}`;
}

function formatShortDate(value) {
    return value.toLocaleString("en-US", { month: "short", day: "numeric" });
}

function shiftMonth(delta) {
    const moved = new Date(schedulerState.year, schedulerState.monthIndex + delta, 1);
    schedulerState.year = moved.getFullYear();
    schedulerState.monthIndex = moved.getMonth();

    const daysInMonth = getDaysInCurrentMonth();
    schedulerState.weekStartDay = Math.min(schedulerState.weekStartDay, daysInMonth);
}

function shiftWeek(deltaWeeks) {
    const weekStart = new Date(schedulerState.year, schedulerState.monthIndex, schedulerState.weekStartDay);
    weekStart.setDate(weekStart.getDate() + deltaWeeks * 7);
    schedulerState.year = weekStart.getFullYear();
    schedulerState.monthIndex = weekStart.getMonth();
    schedulerState.weekStartDay = weekStart.getDate();
}

async function navigateCalendar(direction) {
    const delta = direction === "prev" ? -1 : 1;
    if (schedulerState.currentView === "week") {
        shiftWeek(delta);
    } else {
        shiftMonth(delta);
    }

    await loadSchedulerEvents();
    renderCalendar();
}

function updateCalendarHeadings() {
    const monthLabel = document.getElementById("calendarMonthLabel");
    const rangeLabel = document.getElementById("calendarRangeLabel");
    const monthName = new Date(schedulerState.year, schedulerState.monthIndex, 1).toLocaleString("en-US", { month: "long" });

    if (monthLabel) {
        monthLabel.textContent = `${monthName} ${schedulerState.year}`;
    }

    if (rangeLabel) {
        if (schedulerState.currentView === "month") {
            rangeLabel.textContent = "Monthly maintenance board";
        } else {
            const weekStartDate = new Date(schedulerState.year, schedulerState.monthIndex, schedulerState.weekStartDay);
            const weekEndDate = new Date(weekStartDate);
            weekEndDate.setDate(weekStartDate.getDate() + 6);
            rangeLabel.textContent = `Week view ${formatShortDate(weekStartDate)} - ${formatShortDate(weekEndDate)}`;
        }
    }

    document.querySelectorAll("#calendarViewToggle .view-btn").forEach((button) => {
        const selected = button.dataset.view === schedulerState.currentView;
        button.classList.toggle("active", selected);
        button.setAttribute("aria-pressed", selected ? "true" : "false");
    });
}

function renderMonthView(calendarGrid) {
    const eventsByDay = getAllEvents().reduce((acc, event) => {
        if (!acc[event.day]) {
            acc[event.day] = [];
        }
        acc[event.day].push(event);
        return acc;
    }, {});

    const firstDay = new Date(schedulerState.year, schedulerState.monthIndex, 1).getDay();
    const daysInMonth = getDaysInCurrentMonth();
    const totalCells = 42;

    calendarGrid.className = "calendar-grid month-view";
    calendarGrid.innerHTML = "";

    WEEKDAY_SHORT.forEach((weekday) => {
        const header = createElement("div", "weekday-header", weekday);
        calendarGrid.appendChild(header);
    });

    for (let cell = 0; cell < totalCells; cell += 1) {
        const day = cell - firstDay + 1;
        const inMonth = day >= 1 && day <= daysInMonth;
        const isPast = inMonth && isDateInPast(schedulerState.year, schedulerState.monthIndex, day);
        const dayBox = createElement("div", `day-box${inMonth ? "" : " outside-month"}${isPast ? " past-date" : ""}`);

        if (!inMonth) {
            calendarGrid.appendChild(dayBox);
            continue;
        }

        dayBox.dataset.day = String(day);
        dayBox.dataset.isPast = isPast;
        const dayLabel = createElement("div", "day-label", String(day));
        dayBox.appendChild(dayLabel);

        const tagWrap = createElement("div", "tags-wrap");
        const events = (eventsByDay[day] || []).sort((a, b) => parseTimeToMinutes(a.time || "08:00") - parseTimeToMinutes(b.time || "08:00"));

        events.forEach((event) => {
            const tag = createElement("button", `equip-tag ${event.status}`);
            tag.type = "button";
            tag.dataset.equipment = event.equipment;
            tag.dataset.status = event.status;
            tag.dataset.eventId = event.id;
            tag.innerHTML = `<span class="event-time-pill">${escapeHtml(event.time || "08:00")}</span>${escapeHtml(event.equipment)}`;
            if (event.fresh) {
                tag.classList.add("fresh");
            }
            tag.addEventListener("click", (e) => {
                e.preventDefault();
                e.stopPropagation();
                openEditModal(event.id, event.equipment, event.day, event.time, event.durationMins);
            });
            tagWrap.appendChild(tag);
        });

        dayBox.appendChild(tagWrap);
        calendarGrid.appendChild(dayBox);
    }
}

function renderWeekView(calendarGrid) {
    calendarGrid.className = "calendar-grid week-view";
    calendarGrid.innerHTML = "";

    const weekShell = createElement("div", "week-shell");
    const timeRail = createElement("div", "time-rail");
    const weekColumns = createElement("div", "week-columns");

    const allEvents = getAllEvents();

    for (let hour = WEEK_START_HOUR; hour <= WEEK_END_HOUR; hour += 1) {
        const label = createElement("div", "time-slot", toDisplayTime(hour * 60));
        timeRail.appendChild(label);
    }

    for (let offset = 0; offset < 7; offset += 1) {
        const dayNumber = schedulerState.weekStartDay + offset;
        const weekDate = new Date(schedulerState.year, schedulerState.monthIndex, dayNumber);
        const dayCol = createElement("div", "week-day-column");
        const dayHead = createElement("div", "week-day-head");
        dayHead.innerHTML = `<p>${WEEKDAY_LABELS[weekDate.getDay()]}</p><strong>${weekDate.getDate()}</strong>`;

        const dayTrack = createElement("div", "week-day-track");
        dayTrack.style.height = `${(WEEK_END_HOUR - WEEK_START_HOUR + 1) * WEEK_PX_PER_HOUR}px`;

        for (let hour = WEEK_START_HOUR; hour <= WEEK_END_HOUR; hour += 1) {
            const line = createElement("div", "hour-line");
            line.style.top = `${(hour - WEEK_START_HOUR) * WEEK_PX_PER_HOUR}px`;
            dayTrack.appendChild(line);
        }

        const dayEvents = allEvents
            .filter((event) => event.day === dayNumber)
            .sort((a, b) => parseTimeToMinutes(a.time || "08:00") - parseTimeToMinutes(b.time || "08:00"));

        dayEvents.forEach((event) => {
            const startMins = parseTimeToMinutes(event.time || "08:00");
            const durationMins = event.durationMins || 90;
            const top = ((startMins - WEEK_START_HOUR * 60) / 60) * WEEK_PX_PER_HOUR;
            const height = Math.max((durationMins / 60) * WEEK_PX_PER_HOUR, 36);
            const eventCard = createElement("button", `week-event ${event.status}`);
            eventCard.type = "button";
            eventCard.style.top = `${Math.max(top, 4)}px`;
            eventCard.style.height = `${height}px`;
            eventCard.innerHTML = `
                <strong>${escapeHtml(event.equipment)}</strong>
                <span>${formatEventRange(event)}</span>
            `;
            if (event.fresh) {
                eventCard.classList.add("fresh");
            }
            eventCard.addEventListener("click", (e) => {
                e.preventDefault();
                e.stopPropagation();
                openEditModal(event.id, event.equipment, event.day, event.time, event.durationMins);
            });
            dayTrack.appendChild(eventCard);
        });

        dayCol.appendChild(dayHead);
        dayCol.appendChild(dayTrack);
        weekColumns.appendChild(dayCol);
    }

    weekShell.appendChild(timeRail);
    weekShell.appendChild(weekColumns);
    calendarGrid.appendChild(weekShell);
}

function renderCalendar() {
    const calendarGrid = document.getElementById("calendarGrid");
    if (!calendarGrid) {
        return;
    }

    updateCalendarHeadings();
    if (schedulerState.currentView === "week") {
        renderWeekView(calendarGrid);
    } else {
        renderMonthView(calendarGrid);
    }
}

function openChatPanel() {
    const drawer = document.getElementById("chatDrawer");
    if (!drawer) {
        return;
    }
    drawer.classList.add("open");
    drawer.setAttribute("aria-hidden", "false");
}

function closeChatPanel() {
    const drawer = document.getElementById("chatDrawer");
    if (!drawer) {
        return;
    }
    drawer.classList.remove("open");
    drawer.setAttribute("aria-hidden", "true");
}

function getSelectedEquipment() {
    const checks = Array.from(document.querySelectorAll("#multiSelectMenu input[type='checkbox']:checked"));
    return checks.map((check) => check.value);
}

function updateEquipmentSelectionDisplay() {
    const multiSelectToggle = document.getElementById("multiSelectToggle");
    if (!multiSelectToggle) {
        return;
    }

    const selected = getSelectedEquipment();
    if (!selected.length) {
        multiSelectToggle.textContent = "Select equipment";
        multiSelectToggle.title = "No equipment selected";
        return;
    }

    const maxVisible = 2;
    const toggleText =
        selected.length <= maxVisible
            ? selected.join(", ")
            : `${selected.slice(0, maxVisible).join(", ")} +${selected.length - maxVisible} more`;

    multiSelectToggle.textContent = toggleText;
    multiSelectToggle.title = selected.join(", ");
}

function appendChatMessage(text, sender, extraClass = "") {
    const chatLog = document.getElementById("chatLog");
    if (!chatLog) {
        return null;
    }
    const msg = createElement("div", `msg ${sender} ${extraClass}`.trim(), text);
    chatLog.appendChild(msg);
    chatLog.scrollTop = chatLog.scrollHeight;
    return msg;
}

function openConfirmModal() {
    const modal = document.getElementById("confirmModal");
    if (!modal) {
        return;
    }
    modal.classList.add("open");
    modal.setAttribute("aria-hidden", "false");
}

function closeConfirmModal() {
    const modal = document.getElementById("confirmModal");
    if (!modal) {
        return;
    }
    modal.classList.remove("open");
    modal.setAttribute("aria-hidden", "true");
}

function openEditModal(eventId, equipment, day, time, durationMins) {
    const modal = document.getElementById("editEventModal");
    if (!modal) {
        return;
    }
    document.getElementById("editEventId").value = eventId;
    document.getElementById("editEventEquipment").value = equipment;
    document.getElementById("editEventDay").value = day;
    document.getElementById("editEventTime").value = time;
    document.getElementById("editEventDuration").value = durationMins;
    modal.classList.add("open");
    modal.setAttribute("aria-hidden", "false");
}

function closeEditModal() {
    const modal = document.getElementById("editEventModal");
    if (!modal) {
        return;
    }
    modal.classList.remove("open");
    modal.setAttribute("aria-hidden", "true");
}

function bindSchedulerEvents() {
    const scheduleNowBtn = document.getElementById("scheduleNowBtn");
    const closeChatBtn = document.getElementById("closeChatBtn");
    const chatDrawer = document.getElementById("chatDrawer");
    const multiSelectRoot = document.getElementById("multiSelectRoot");
    const multiSelectToggle = document.getElementById("multiSelectToggle");
    const chatForm = document.getElementById("chatForm");
    const chatInput = document.getElementById("chatInput");
    const scheduleActions = document.getElementById("scheduleActions");
    const cancelConfirmBtn = document.getElementById("cancelConfirmBtn");
    const confirmAddBtn = document.getElementById("confirmAddBtn");
    const calendarViewToggle = document.getElementById("calendarViewToggle");
    const calendarPrevBtn = document.getElementById("calendarPrevBtn");
    const calendarNextBtn = document.getElementById("calendarNextBtn");

    if (calendarViewToggle) {
        calendarViewToggle.addEventListener("click", (event) => {
            const target = event.target;
            if (!(target instanceof HTMLButtonElement)) {
                return;
            }

            const nextView = target.dataset.view;
            if ((nextView === "month" || nextView === "week") && nextView !== schedulerState.currentView) {
                schedulerState.currentView = nextView;
                renderCalendar();
            }
        });
    }

    if (calendarPrevBtn) {
        calendarPrevBtn.addEventListener("click", () => {
            navigateCalendar("prev");
        });
    }

    if (calendarNextBtn) {
        calendarNextBtn.addEventListener("click", () => {
            navigateCalendar("next");
        });
    }

    if (scheduleNowBtn) {
        scheduleNowBtn.addEventListener("click", openChatPanel);
    }

    if (closeChatBtn) {
        closeChatBtn.addEventListener("click", closeChatPanel);
    }

    if (chatDrawer) {
        chatDrawer.addEventListener("click", (event) => {
            if (event.target === chatDrawer) {
                closeChatPanel();
            }
        });
    }

    if (multiSelectToggle && multiSelectRoot) {
        multiSelectToggle.addEventListener("click", () => multiSelectRoot.classList.toggle("open"));

        const multiSelectChecks = Array.from(document.querySelectorAll("#multiSelectMenu input[type='checkbox']"));
        multiSelectChecks.forEach((checkbox) => {
            checkbox.addEventListener("change", updateEquipmentSelectionDisplay);
        });

        updateEquipmentSelectionDisplay();

        document.addEventListener("click", (event) => {
            if (!multiSelectRoot.contains(event.target)) {
                multiSelectRoot.classList.remove("open");
            }
        });
    }

    if (chatForm && chatInput && scheduleActions) {
        chatForm.addEventListener("submit", async (event) => {
            event.preventDefault();

            const text = chatInput.value.trim();
            if (!text) {
                return;
            }

            appendChatMessage(text, "user");
            chatInput.value = "";

            const loadingMsg = appendChatMessage("AI planning engine evaluating constraints...", "ai", "loading");
            const selectedEquipment = getSelectedEquipment();

            const chatPayload = await fetchChatResponse(text, selectedEquipment);
            const chatReply = chatPayload ? chatPayload.response : null;
            const parsed = chatPayload ? chatPayload.recommendations : [];
            schedulerState.parsedRecommendations = parsed;

            if (loadingMsg) {
                loadingMsg.remove();
            }

            if (chatReply) {
                const sources = chatPayload.sources.length ? `\n\nSources:\n${chatPayload.sources.join("\n")}` : "";
                appendChatMessage(chatReply + sources, "ai");
            }

            if (parsed.length) {
                // Show the month being suggested, so "Add to Schedule" saves to it.
                if (parsed[0].year && parsed[0].month) {
                    schedulerState.year = parsed[0].year;
                    schedulerState.monthIndex = parsed[0].month - 1;
                    schedulerState.weekStartDay = parsed[0].day;
                    await loadSchedulerEvents();
                    renderCalendar();
                }
                if (!chatReply) {
                    const monthName = getMonthName(schedulerState.monthIndex);
                    const aiResponseText = `Recommended Schedule:\n${parsed
                        .map((item) => `${item.equipment} -> ${monthName} ${item.day}, ${item.time} (${item.priority})`)
                        .join("\n")}`;
                    appendChatMessage(aiResponseText, "ai");
                }

                const monthName = getMonthName(schedulerState.monthIndex);
                const rows = parsed
                    .map((item) => `<li>${escapeHtml(item.equipment)} :: ${monthName} ${Number(item.day)} at ${escapeHtml(item.time)} :: ${escapeHtml(item.priority)}</li>`)
                    .join("");
                scheduleActions.innerHTML = `
                    <div class="recommendations">
                        <p><strong>Schedule detected.</strong></p>
                        <ul>${rows}</ul>
                        <button id="addScheduleBtn" class="btn btn-primary" type="button">Add to Schedule</button>
                    </div>
                `;

                const addScheduleBtn = document.getElementById("addScheduleBtn");
                if (addScheduleBtn) {
                    addScheduleBtn.addEventListener("click", openConfirmModal);
                }

                scheduleActions.scrollTop = 0;
                scheduleActions.scrollIntoView({ behavior: "smooth", block: "nearest" });
            } else if (!chatReply) {
                appendChatMessage("Unable to generate a response right now. Please try again.", "ai");
            }
        });
    }

    if (cancelConfirmBtn) {
        cancelConfirmBtn.addEventListener("click", closeConfirmModal);
    }

    if (confirmAddBtn) {
        confirmAddBtn.addEventListener("click", async () => {
            // Validate all recommendations are for future dates
            const today = getTodayDate();
            for (const rec of schedulerState.parsedRecommendations) {
                if (isDateInPast(schedulerState.year, schedulerState.monthIndex, rec.day)) {
                    appendChatMessage(`Cannot add schedule: ${rec.equipment} is scheduled for a past date (${rec.day}).`, "ai");
                    return;
                }
            }

            const result = await addToCalendar(schedulerState.parsedRecommendations);
            if (!result.success) {
                appendChatMessage(result.error || "Unable to add schedule via API right now. Please try again.", "ai");
                return;
            }
            closeConfirmModal();
            closeChatPanel();
            schedulerState.parsedRecommendations = [];

            const scheduleActionsTarget = document.getElementById("scheduleActions");
            if (scheduleActionsTarget) {
                scheduleActionsTarget.innerHTML = "";
            }
        });
    }

    const cancelEditBtn = document.getElementById("cancelEditBtn");
    const editEventForm = document.getElementById("editEventForm");

    if (cancelEditBtn) {
        cancelEditBtn.addEventListener("click", (e) => {
            e.preventDefault();
            closeEditModal();
        });
    }

    if (editEventForm) {
        editEventForm.addEventListener("submit", async (e) => {
            e.preventDefault();
            const eventId = document.getElementById("editEventId").value;
            const equipment = document.getElementById("editEventEquipment").value;
            const day = parseInt(document.getElementById("editEventDay").value, 10);
            const time = document.getElementById("editEventTime").value;
            const durationMins = parseInt(document.getElementById("editEventDuration").value, 10);

            // Validate date is not in the past
            if (isDateInPast(schedulerState.year, schedulerState.monthIndex, day)) {
                alert("Cannot schedule events on past dates.");
                return;
            }

            const result = await updateEvent(eventId, schedulerState.year, schedulerState.monthIndex + 1, equipment, day, time, durationMins);
            if (!result.success) {
                alert(result.error || "Failed to update event. Please try again.");
                return;
            }
            closeEditModal();
        });
    }
}

function buildLineChartSvg(values) {
    const width = 420;
    const height = 190;
    const maxValue = Math.max(...values, 100);
    const minValue = Math.min(...values, 0);
    const range = Math.max(1, maxValue - minValue);

    const points = values.map((value, index) => {
        const x = (index / (values.length - 1)) * (width - 24) + 12;
        const y = height - ((value - minValue) / range) * (height - 34) - 12;
        return { x, y };
    });

    const path = points.map((point, index) => `${index === 0 ? "M" : "L"}${point.x.toFixed(2)} ${point.y.toFixed(2)}`).join(" ");
    const areaPath = `${path} L ${points[points.length - 1].x.toFixed(2)} ${(height - 8).toFixed(2)} L ${points[0].x.toFixed(2)} ${(height - 8).toFixed(2)} Z`;

    const markers = points
        .map((point) => `<circle cx="${point.x.toFixed(2)}" cy="${point.y.toFixed(2)}" r="3.2" fill="rgba(0,229,255,0.95)" />`)
        .join("");

    return `
        <svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" aria-hidden="true">
            <defs>
                <linearGradient id="usageAreaGradient" x1="0" x2="0" y1="0" y2="1">
                    <stop offset="0%" stop-color="rgba(0,229,255,0.42)" />
                    <stop offset="100%" stop-color="rgba(0,229,255,0.04)" />
                </linearGradient>
            </defs>
            <g stroke="rgba(154,191,219,0.25)" stroke-width="1">
                <line x1="12" y1="24" x2="408" y2="24" />
                <line x1="12" y1="74" x2="408" y2="74" />
                <line x1="12" y1="124" x2="408" y2="124" />
                <line x1="12" y1="174" x2="408" y2="174" />
            </g>
            <path d="${areaPath}" fill="url(#usageAreaGradient)" />
            <path d="${path}" fill="none" stroke="rgba(0,229,255,0.95)" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" />
            ${markers}
        </svg>
    `;
}

function buildPieChartSvg(mix) {
    const total = Math.max(1, mix.healthy + mix.warning + mix.critical);
    const healthyEnd = (mix.healthy / total) * 360;
    const warningEnd = healthyEnd + (mix.warning / total) * 360;

    return `
        <div class="pie-ring" style="background: conic-gradient(
            var(--green) 0deg ${healthyEnd.toFixed(2)}deg,
            var(--yellow) ${healthyEnd.toFixed(2)}deg ${warningEnd.toFixed(2)}deg,
            var(--red) ${warningEnd.toFixed(2)}deg 360deg
        );">
            <div class="pie-center">${mix.healthy}%<span>healthy</span></div>
        </div>
    `;
}

function renderLandingEquipmentAnalytics(equipmentName) {
    const profile = equipmentProfiles[equipmentName];
    const lineTarget = document.getElementById("usageLineChart");
    const pieTarget = document.getElementById("healthPieChart");
    const legendTarget = document.getElementById("healthLegend");

    if (!profile || !lineTarget || !pieTarget || !legendTarget) {
        return;
    }

    lineTarget.innerHTML = buildLineChartSvg(profile.usage);
    pieTarget.innerHTML = buildPieChartSvg(profile.healthMix);
    lineTarget.setAttribute("aria-label", `${equipmentName} usage line chart for last 7 days`);
    pieTarget.setAttribute(
        "aria-label",
        `${equipmentName} health pie chart with ${profile.healthMix.healthy} percent healthy, ${profile.healthMix.warning} percent warning, ${profile.healthMix.critical} percent critical`
    );

    legendTarget.innerHTML = `
        <p><span class="dot healthy"></span>Healthy ${profile.healthMix.healthy}%</p>
        <p><span class="dot warning"></span>Warning ${profile.healthMix.warning}%</p>
        <p><span class="dot critical"></span>Critical ${profile.healthMix.critical}%</p>
    `;
}

function initLandingEquipmentControls() {
    const selector = document.getElementById("landingEquipmentSelect");
    if (!selector) {
        return;
    }

    const equipmentNames = equipmentList.length ? equipmentList : Object.keys(equipmentProfiles);
    if (!equipmentNames.length) {
        selector.innerHTML = "";
        return;
    }
    selector.innerHTML = equipmentNames.map((name) => `<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`).join("");

    selector.addEventListener("change", () => {
        renderLandingEquipmentAnalytics(selector.value);
    });

    renderLandingEquipmentAnalytics(equipmentNames[0]);
}

async function initLanding() {
    await loadEquipmentProfiles();
    await loadEquipmentList();
    initLandingEquipmentControls();

    const reveals = document.querySelectorAll(".reveal");
    reveals.forEach((item, index) => {
        item.style.animationDelay = `${index * 120 + 60}ms`;
    });
}

async function initScheduler() {
    await loadEquipmentProfiles();
    await loadEquipmentList();
    renderSchedulerEquipmentFilter();
    await loadSchedulerEvents();
    renderCalendar();
    bindSchedulerEvents();

    const reveals = document.querySelectorAll(".reveal");
    reveals.forEach((item, index) => {
        item.style.animationDelay = `${index * 120 + 60}ms`;
    });
}

document.addEventListener("DOMContentLoaded", async () => {
    applyTheme(getPreferredTheme());
    bindThemeToggle();

    const page = document.body.dataset.page;
    if (page === "scheduler") {
        await initScheduler();
    } else {
        await initLanding();
    }
});
