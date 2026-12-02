import './csrf.js';

// Declarar la variable calendar en el ámbito global
let calendar;
let calendarRendered = false;

// Inicialización del calendario
document.addEventListener('DOMContentLoaded', function () {
    const calendarEl = document.getElementById('calendar');
    const solicitudes = calendarEl ? JSON.parse(calendarEl.getAttribute('data-events')) : [];

    if (calendarEl) {
        const events = [];

        const getEventColor = (estado, tipo) => {
            if (tipo === 'preventivo') {
                return '#7c3aed';
            }

            switch (estado) {
                case 'solicitado':
                    return '#64748b';
                case 'en proceso':
                    return '#2563eb';
                case 'en revision':
                    return '#f59e0b';
                case 'finalizada':
                    return '#16a34a';
                default:
                    return '#64748b';
            }
        };

        const getEventClassName = (estado, tipo) => {
            if (tipo === 'preventivo') {
                return 'fc-event--preventivo';
            }

            switch (estado) {
                case 'en proceso':
                    return 'fc-event--in-progress';
                case 'finalizada':
                    return 'fc-event--completed';
                case 'en revision':
                    return 'fc-event--review';
                case 'solicitado':
                    return 'fc-event--requested';
                default:
                    return 'fc-event--default';
            }
        };

        const capitalizeStatus = (estado) => {
            if (!estado) return '';
            return estado
                .toString()
                .toLowerCase()
                .replace(/_/g, ' ')
                .split(' ')
                .map(word => word.charAt(0).toUpperCase() + word.slice(1))
                .join(' ');
        };

        for (let solicitud of solicitudes) {
            const tipo = solicitud.tipo || 'ot';
            const color = getEventColor(solicitud.estado, tipo);
            events.push({
                id: tipo === 'preventivo' ? `preventivo-${solicitud.tarea_id}` : solicitud.consecutivo,
                title: tipo === 'preventivo' ? `Preventivo #${solicitud.tarea_id}` : `OT-${solicitud.consecutivo}`,
                start: solicitud.fecha,
                classNames: [getEventClassName(solicitud.estado, tipo)],
                backgroundColor: color,
                borderColor: color,
                textColor: '#ffffff',
                extendedProps: {
                    ...solicitud,
                    tipo,
                    statusLabel: capitalizeStatus(solicitud.estado)
                }
            });
        }

        calendar = new FullCalendar.Calendar(calendarEl, {
            initialView: 'dayGridMonth',
            headerToolbar: {
                left: 'title',
                right: 'prev,next today'
            },
            buttonText: {
                today: 'Hoy'
            },
            titleFormat: {
                month: 'long',
                year: 'numeric'
            },
            eventDisplay: 'block',
            displayEventTime: true,
            eventTimeFormat: {
                hour: '2-digit',
                minute: '2-digit',
                hour12: false
            },
            dayMaxEvents: false,
            events: events,
            eventContent: function(info) {
                const statusText = info.event.extendedProps.statusLabel;
                const isPreventivo = info.event.extendedProps.tipo === 'preventivo';
                const container = document.createElement('div');
                container.className = `fc-event-custom${isPreventivo ? ' fc-event-custom--preventivo' : ''}`;

                if (info.timeText) {
                    const time = document.createElement('span');
                    time.className = 'fc-event-custom-time';
                    time.textContent = info.timeText;
                    container.appendChild(time);

                    const separator = document.createElement('span');
                    separator.className = 'fc-event-custom-separator';
                    separator.textContent = '-';
                    container.appendChild(separator);
                }

                const title = document.createElement('div');
                title.className = 'fc-event-custom-title';
                title.textContent = info.event.title;
                container.appendChild(title);

                const compactTitle = document.createElement('span');
                compactTitle.className = 'fc-event-custom-compact-title';
                const eventNumber = info.event.extendedProps.consecutivo;
                const preventiveId = info.event.extendedProps.tarea_id;
                compactTitle.textContent = isPreventivo
                    ? `P${preventiveId}`
                    : eventNumber != null
                        ? String(eventNumber)
                        : info.event.title.replace(/^OT-/, '');
                container.appendChild(compactTitle);

                if (statusText) {
                    const status = document.createElement('div');
                    status.className = 'fc-event-custom-status';
                    status.textContent = statusText;
                    container.appendChild(status);
                }

                return { domNodes: [container] };
            },
            eventClick: function(info) {
                if (info.event.extendedProps.tipo === 'preventivo') {
                    if (typeof window.openPreventivoModalForDragDrop === 'function') {
                        window.openPreventivoModalForDragDrop(info.event.extendedProps.tarea_id);
                    }
                    return;
                }

                if (typeof window.openSolicitudModal === 'function') {
                    window.openSolicitudModal(info.event.extendedProps.consecutivo);
                }
            },
            height: '100%'
        });

        window.calendar = calendar;

        window.renderCalendar = function () {
            if (!calendarRendered) {
                calendar.render();
                calendarRendered = true;
            }
            calendar.updateSize();
        };
    }
});

// Exponer calendar globalmente si no se ha creado aún
if (!window.calendar) {
    window.calendar = calendar;
}

