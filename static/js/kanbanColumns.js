import './csrf.js';

// Declarar la variable calendar en el ámbito global
let calendar;

// Permitir arrastrar y soltar en las columnas
function allowDrop(event) {
    event.preventDefault();
}

// Función que se ejecuta cuando se inicia el arrastre
function drag(event) {
    event.dataTransfer.setData("text", event.target.id);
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

function touchStart(event) {
    draggedElement = event.target.closest('.kanban-card');
    if (draggedElement) {
        draggedElement.style.opacity = '0.5';
        event.preventDefault();
    }
}

function touchMove(event) {
    if (draggedElement) {
        event.preventDefault();
    }
}

function touchEnd(event) {
    if (draggedElement) {
        resetDragStyles(draggedElement);
        draggedElement.style.opacity = '1';
        const touch = event.changedTouches[0];
        const dropTarget = document.elementFromPoint(touch.clientX, touch.clientY);
        const column = dropTarget ? dropTarget.closest('.kanban-column') : null;

        if (column) {
            const columnId = column.id;
            const isPrevention = draggedElement.id.startsWith('tarea-'); // Detectar si es preventivo

            // Abrir modal cuando se arrastra a "ot_en_proceso"
            if (columnId === "ot_en_proceso") {
                if (isPrevention) {
                    // Para preventivos
                    const tareaId = draggedElement.id.split('-')[1];
                    window.openPreventivoModalForDragDrop(tareaId);
                    draggedElement = null;
                    return;
                } else {
                    // Para solicitudes
                    const numeroSolicitud = draggedElement.id.split('-')[1];
                    const solicitud = { numero: numeroSolicitud };
                    window.openModal(solicitud);
                    draggedElement = null;
                    return;
                }
            }

            column.querySelector('.kanban-content').appendChild(draggedElement);
            updateSolicitudState(draggedElement, columnId);
        }
        draggedElement = null;
    }
}

// Agregar event listeners para touch
document.addEventListener('DOMContentLoaded', function() {
    document.addEventListener('touchstart', touchStart, { passive: false });
    document.addEventListener('touchmove', touchMove, { passive: false });
    document.addEventListener('touchend', touchEnd, { passive: false });
});

// Función para manejar el evento de 'drop'
function dropDesktop(event) {
    event.preventDefault();
    const data = event.dataTransfer.getData("text/plain");
    const card = document.getElementById(data);
    if (!card) return;
    resetDragStyles(card);
    const column = event.target.closest('.kanban-column');

    if (column) {
        const columnId = column.id;
        const isPrevention = card.id.startsWith('tarea-'); // Detectar si es preventivo

        // Abrir modal cuando se arrastra a "ot_en_proceso"
        if (columnId === "ot_en_proceso") {
            if (isPrevention) {
                // Para preventivos
                const tareaId = card.id.split('-')[1];
                window.openPreventivoModalForDragDrop(tareaId);
                return;
            } else {
                // Para solicitudes
                const numeroSolicitud = card.id.split('-')[1];
                const solicitud = { numero: numeroSolicitud };
                window.openModal(solicitud);
                return;
            }
        }

        column.querySelector('.kanban-content').appendChild(card);
        updateSolicitudState(card, columnId);
    }
}

// Función para manejar el evento de 'drop'
function drop(event) {
    event.preventDefault();
    const data = event.dataTransfer.getData("text/plain");
    const card = document.getElementById(data);
    if (!card) return;
    resetDragStyles(card);
    const column = event.target.closest('.kanban-column');

    if (column) {
        const columnId = column.id;
        const isPrevention = card.id.startsWith('tarea-'); // Detectar si es preventivo

        // Abrir modal cuando se arrastra a "ot_en_proceso"
        if (columnId === "ot_en_proceso") {
            if (isPrevention) {
                // Para preventivos
                const tareaId = card.id.split('-')[1];
                window.openPreventivoModalForDragDrop(tareaId);
                return;
            } else {
                // Para solicitudes
                const numeroSolicitud = card.id.split('-')[1];
                const solicitud = { numero: numeroSolicitud };
                window.openModal(solicitud);
                return;
            }
        }

        column.querySelector('.kanban-content').appendChild(card);
        updateSolicitudState(card, columnId);
    }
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
            } else {
                console.log('Error al actualizar el estado:', data.message);
            }
        })
        .catch(error => console.log('Error:', error));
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
    document.addEventListener('dragend', function(event) {
        const card = event.target.closest('.kanban-card');
        if (card) resetDragStyles(card);
    });
});