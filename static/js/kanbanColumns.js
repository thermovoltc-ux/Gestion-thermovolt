import './csrf.js';

// Declarar la variable calendar en el ámbito global
let calendar;

const KANBAN_COLUMN_ORDER = ['solicitudes', 'ot_en_proceso', 'ot_en_revision', 'ot_finalizada'];
let draggedCard = null;

function isAdminUser() {
    const userData = document.getElementById('django-url');
    return Boolean(userData && userData.dataset.isAdmin === 'true');
}

function canStartDragging(card, showAlert) {
    const sourceColumn = card.closest('.kanban-column');
    if (!sourceColumn) return false;

    if (sourceColumn.id === 'ot_en_proceso') {
        if (showAlert) {
            alert('Las OTs en proceso no se pueden arrastrar. Debes cerrar el informe para moverla a revisión.');
        }
        return false;
    }

    if (sourceColumn.id === 'ot_finalizada') return false;

    if (sourceColumn.id === 'ot_en_revision' && !isAdminUser()) {
        if (showAlert) {
            alert('Solo los administradores pueden aprobar OTs en revisión.');
        }
        return false;
    }

    return true;
}

function canDropCardIntoColumn(card, destinationColumn) {
    const sourceColumn = card.closest('.kanban-column');
    if (!sourceColumn || !destinationColumn) return false;

    const sourceIndex = KANBAN_COLUMN_ORDER.indexOf(sourceColumn.id);
    const destinationIndex = KANBAN_COLUMN_ORDER.indexOf(destinationColumn.id);
    if (sourceIndex < 0 || destinationIndex !== sourceIndex + 1) return false;

    if (sourceColumn.id === 'solicitudes' && destinationColumn.id === 'ot_en_proceso') {
        return true;
    }

    return sourceColumn.id === 'ot_en_revision'
        && destinationColumn.id === 'ot_finalizada'
        && isAdminUser();
}

// Permitir arrastrar y soltar solo hacia la columna inmediata siguiente.
function allowDrop(event) {
    const destinationColumn = event.target.closest('.kanban-column');
    if (!draggedCard || !canDropCardIntoColumn(draggedCard, destinationColumn)) {
        if (event.dataTransfer) event.dataTransfer.dropEffect = 'none';
        return;
    }

    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
}

// Función que se ejecuta cuando se inicia el arrastre
function drag(event) {
    const card = event.target.closest('.kanban-card');
    if (!card || !canStartDragging(card, true)) {
        draggedCard = null;
        event.preventDefault();
        return;
    }

    draggedCard = card;
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', card.id);
}

// Hacer que las funciones estén disponibles en el ámbito global
window.allowDrop = allowDrop;
window.drag = drag;
window.drop = drop;
window.dropDesktop = dropDesktop;

function resetDragStyles(card) {
    card.style.position = '';
    card.style.top = '';
    card.style.left = '';
    card.style.transform = '';
    card.style.zIndex = '';
    card.style.width = '';
}

// Touch support for mobile
let draggedElement = null;
let touchStartPosition = null;
let touchDragTimer = null;
let touchDragActive = false;

function resetTouchDrag() {
    clearTimeout(touchDragTimer);
    touchDragTimer = null;
    if (draggedElement) {
        resetDragStyles(draggedElement);
        draggedElement.style.opacity = '1';
    }
    draggedElement = null;
    touchStartPosition = null;
    touchDragActive = false;
}

function touchStart(event) {
    resetTouchDrag();
    if (event.touches.length !== 1) return;

    const card = event.target.closest('.kanban-card');
    if (!card || !canStartDragging(card, false)) return;

    draggedElement = card;
    touchStartPosition = {
        x: event.touches[0].clientX,
        y: event.touches[0].clientY
    };
    touchDragActive = false;
    touchDragTimer = window.setTimeout(function () {
        if (!draggedElement) return;
        touchDragActive = true;
        draggedElement.style.opacity = '0.5';
    }, 250);
}

function touchMove(event) {
    if (!draggedElement || !touchStartPosition || !event.touches.length) return;

    const touch = event.touches[0];
    const deltaX = touch.clientX - touchStartPosition.x;
    const deltaY = touch.clientY - touchStartPosition.y;

    if (!touchDragActive) {
        if (Math.hypot(deltaX, deltaY) > 10) {
            clearTimeout(touchDragTimer);
            touchDragTimer = null;
            draggedElement = null;
            touchStartPosition = null;
        }
        return;
    }

    event.preventDefault();
}

function touchEnd(event) {
    const card = draggedElement;
    const shouldDrop = touchDragActive;
    clearTimeout(touchDragTimer);
    touchDragTimer = null;

    if (card && shouldDrop) {
        resetDragStyles(card);
        card.style.opacity = '1';
        const touch = event.changedTouches && event.changedTouches[0];
        const dropTarget = touch ? document.elementFromPoint(touch.clientX, touch.clientY) : null;
        const column = dropTarget ? dropTarget.closest('.kanban-column') : null;

        if (column) handleCardDrop(card, column);
    }

    draggedElement = null;
    touchStartPosition = null;
    touchDragActive = false;
}

function touchCancel() {
    resetTouchDrag();
}

function handleCardDrop(card, destinationColumn) {
    if (!canDropCardIntoColumn(card, destinationColumn)) return false;

    const columnId = destinationColumn.id;
    if (columnId === 'ot_en_proceso') {
        if (card.id.startsWith('tarea-')) {
            window.openPreventivoModalForDragDrop(card.id.split('-')[1]);
        } else {
            window.openModal({ numero: card.id.split('-')[1] });
        }
        return true;
    }

    const content = destinationColumn.querySelector('.kanban-content');
    if (!content) return false;

    resetDragStyles(card);
    content.appendChild(card);
    updateSolicitudState(card, columnId);
    return true;
}

function handleDropEvent(event) {
    event.preventDefault();
    const cardId = event.dataTransfer ? event.dataTransfer.getData('text/plain') : '';
    const card = draggedCard || document.getElementById(cardId);
    const destinationColumn = event.target.closest('.kanban-column');
    if (card) handleCardDrop(card, destinationColumn);
    draggedCard = null;
}

function dropDesktop(event) {
    handleDropEvent(event);
}

function drop(event) {
    handleDropEvent(event);
}

// Actualiza el estado de la solicitud o tarea en el backend
function updateSolicitudState(card, columnId) {
    const cardId = card.id;
    const isPrevention = cardId.startsWith('tarea-'); // Detectar si es preventivo
    
    if (isPrevention) {
        // Manejar actualización de tarea de mantenimiento preventivo
        const tareaId = cardId.split('-')[1];
        let nuevoEstado = "";
        
        if (columnId === "solicitudes") {
            nuevoEstado = "pendiente";
        } else if (columnId === "ot_en_proceso") {
            nuevoEstado = "en_progreso";
        } else if (columnId === "ot_en_revision") {
            nuevoEstado = "completada";
        } else if (columnId === "ot_finalizada") {
            nuevoEstado = "completada";
        }
        
        if (!nuevoEstado) return; // No hacer nada si no hay estado válido
        
        fetch(`/Gestion_ot/tarea/${tareaId}/actualizar/`, {
            method: 'POST',
            headers: {
                'Content-Type': 'application/x-www-form-urlencoded',
                'X-CSRFToken': getCSRFToken()
            },
            body: new URLSearchParams({
                'estado': nuevoEstado
            })
        })
        .then(response => response.json())
        .then(data => {
            if (data.success) {
                console.log('Tarea actualizada exitosamente:', data.message);
            } else {
                console.log('Error al actualizar la tarea:', data.error);
            }
        })
        .catch(error => console.log('Error:', error));
    } else {
        // Manejar actualización de solicitud (lógica original)
        const numeroSolicitud = cardId.split('-')[1];
        let nuevoEstado = "";

        if (columnId === "solicitudes") {
            nuevoEstado = "solicitado";
        } else if (columnId === "ot_en_proceso") {
            nuevoEstado = "en proceso";
        } else if (columnId === "ot_en_revision") {
            nuevoEstado = "en revision";
        } else if (columnId === "ot_finalizada") {
            nuevoEstado = "finalizada";
        }

        const now = new Date().toISOString();
        fetch('/Gestion_ot/actualizar_estado_solicitud/', {
            method: 'POST',
            headers: {
                'Content-Type': 'application/json',
                'X-CSRFToken': getCSRFToken()
            },
            body: JSON.stringify({
                numero: numeroSolicitud,
                estado: nuevoEstado,
                fecha: now
            })
        })
        .then(response => response.json())
        .then(data => {
            if (data.status === 'ok') {
                console.log('Estado actualizado exitosamente');
                if (data.email_warning) {
                    alert(data.email_warning);
                }
            } else {
                alert(data.message || 'No se pudo actualizar el estado de la OT.');
                window.location.reload();
            }
        })
        .catch(error => {
            console.error('Error al actualizar el estado:', error);
            alert('No se pudo confirmar el cambio de estado. Se recargará el tablero.');
            window.location.reload();
        });
    }
}

// Función para manejar vistas y filtros
document.addEventListener('DOMContentLoaded', function () {
    const djangoUrlEl = document.querySelector('#django-url');
    const baseUrl = djangoUrlEl ? djangoUrlEl.getAttribute('data-url') : '/solicitudes/lista-solicitudes/';

    function showKanban() {
        document.querySelector('.kanban-container').style.display = 'flex';
        document.querySelector('.calendar-container').style.display = 'none';
        document.querySelector('.list-container').style.display = 'none';
    }

    function showCalendar() {
        document.querySelector('.kanban-container').style.display = 'none';
        document.querySelector('.calendar-container').style.display = 'block';
        document.querySelector('.list-container').style.display = 'none';
        if (window.renderCalendar) {
            window.renderCalendar();
        } else if (window.calendar) {
            window.calendar.updateSize();
        }
    }

    function showList() {
        document.querySelector('.kanban-container').style.display = 'none';
        document.querySelector('.calendar-container').style.display = 'none';
        document.querySelector('.list-container').style.display = 'flex';
    }

    window.showKanban = showKanban;
    window.showCalendar = showCalendar;
    window.showList = showList;

    document.getElementById('kanbanButton').addEventListener('click', showKanban);
    document.getElementById('calendarButton').addEventListener('click', showCalendar);
    document.getElementById('listButton').addEventListener('click', showList);

    function toggleFilterSidebar() {
        const filterSidebar = document.getElementById('filter-sidebar');
        const isVisible = filterSidebar.classList.toggle('visible');
        const filterButton = document.querySelector('.filter-button');
        if (filterButton) {
            filterButton.setAttribute('aria-expanded', String(isVisible));
        }
    }

    window.toggleFilterSidebar = toggleFilterSidebar;

    function clearFilter() {
        const filterButton = document.querySelector('.filter-button');
        filterButton.classList.remove('filter-applied');
        localStorage.removeItem('filterApplied');
    }

    function handleFilterFormSubmit(event) {
        if (event && typeof event.preventDefault === 'function') {
            event.preventDefault();
        }

        const filterForm = event && event.currentTarget
            ? event.currentTarget
            : document.getElementById('filter-form');
        if (!filterForm) return;

        const locationInput = filterForm.querySelector('#ubicacion-search');
        const locationIdInput = filterForm.querySelector('#ubicacion_id');
        if (locationInput && locationIdInput) {
            const locationName = locationInput.value.trim().toLocaleLowerCase();
            const selectedLocation = Array.from(filterForm.querySelectorAll('#ubicaciones-list option'))
                .find(option => option.value.trim().toLocaleLowerCase() === locationName);

            if (locationName && !selectedLocation) {
                locationInput.setCustomValidity('Selecciona una ubicación de la lista.');
                locationInput.reportValidity();
                return;
            }

            locationInput.setCustomValidity('');
            locationIdInput.value = selectedLocation ? selectedLocation.dataset.id : '';
        }

        const formData = new FormData(filterForm);
        const params = new URLSearchParams();
        for (const [key, value] of formData.entries()) {
            if (value) {
                params.append(key, value);
            }
        }

        localStorage.setItem('filterApplied', 'true');
        if (filterButton) {
            filterButton.classList.add('filter-applied');
        }

        const url = new URL(filterForm.action || window.location.pathname, window.location.href);
        url.search = params.toString();
        window.location.href = url.toString();
    }

    const filterButton = document.querySelector('.filter-button');
    if (localStorage.getItem('filterApplied') === 'true') {
        filterButton.classList.add('filter-applied');
    } else {
        clearFilter();
    }

    const filterForm = document.getElementById('filter-form');
    if (filterForm) {
        filterForm.addEventListener('submit', handleFilterFormSubmit);
    }

    const locationSearchInput = document.getElementById('ubicacion-search');
    if (locationSearchInput) {
        locationSearchInput.addEventListener('input', function () {
            locationSearchInput.setCustomValidity('');
        });
    }

    window.onclick = function (event) {
        const filterSidebar = document.getElementById('filter-sidebar');
        if (!event.target.matches('.filter-button') && !filterSidebar.contains(event.target)) {
            filterSidebar.classList.remove('visible');
            const filterButton = document.querySelector('.filter-button');
            if (filterButton) {
                filterButton.setAttribute('aria-expanded', 'false');
            }
        }
        var modal = document.getElementById('myModal');
        if (modal && !modal.contains(event.target)) {
            modal.style.display = "none";
        }
    };

    if (filterButton) {
        filterButton.addEventListener('click', function (event) {
            event.stopPropagation();
        });
    }

    const filterIndicator = document.getElementById('filterIndicator');

    function showFilterIndicator() {
        filterIndicator.style.display = 'inline-block';
    }

    function hideFilterIndicator() {
        filterIndicator.style.display = 'none';
    }

    const urlParams = new URLSearchParams(window.location.search);
    if (urlParams.has('fecha_inicio') || urlParams.has('fecha_fin') || urlParams.has('ubicacion_id') || urlParams.has('ubicacion')) {
        showFilterIndicator();
    } else {
        hideFilterIndicator();
    }

    // Agregar event listeners para touch
    document.addEventListener('touchstart', touchStart, { passive: false });
    document.addEventListener('touchmove', touchMove, { passive: false });
    document.addEventListener('touchend', touchEnd, { passive: false });
    document.addEventListener('touchcancel', touchCancel, { passive: false });
    document.addEventListener('dragend', function(event) {
        const card = event.target.closest('.kanban-card');
        if (card) {
            resetDragStyles(card);
            if (draggedCard === card) draggedCard = null;
        }
    });
});