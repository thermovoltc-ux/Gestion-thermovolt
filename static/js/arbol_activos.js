(function() {
    'use strict';

    function esVistaMovilArbol() {
        return window.matchMedia('(max-width: 900px)').matches;
    }

    function initJsTree() {
        if (typeof jQuery === 'undefined') {
            console.error('jsTree: jQuery no está cargado');
            return;
        }
        if (typeof jQuery.fn.jstree === 'undefined') {
            console.error('jsTree: plugin no está cargado');
            return;
        }

        var $arbol = jQuery('#arbol-js');
        if (!$arbol.length) {
            console.warn('jsTree: #arbol-js no encontrado');
            return;
        }
        if ($arbol.data('jstree')) {
            return;
        }

        console.log('[jsTree] Inicializando...');

        $arbol.jstree({
            'core': {
                'data': function(node, callback) {
                    if (node.id === '#') {
                        jQuery.ajax({
                            'url': document.getElementById('arbol-js').dataset.urlApi,
                            'dataType': 'json',
                            'success': function(response) {
                                console.log('[jsTree] Datos recibidos:', response);
                                var data = response && response.data ? response.data : [];
                                var cleanData = data.map(function limpiar(nodo) {
                                    var salida = {
                                        id: nodo.id,
                                        text: nodo.text,
                                        type: nodo.type,
                                        icon: nodo.icon,
                                        a_attr: nodo.a_attr || {}
                                    };
                                    if (nodo.children && nodo.children.length) {
                                        salida.children = nodo.children.map(limpiar);
                                    }
                                    return salida;
                                });
                                console.log('[jsTree] Nodos limpios:', cleanData.length);
                                console.log('[jsTree] Primer nodo:', cleanData[0]);
                                callback(cleanData);
                            },
                            'error': function(xhr, status, error) {
                                console.error('[jsTree] Error:', xhr.status, error);
                                callback([]);
                            }
                        });
                    } else {
                        callback(node.children || []);
                    }
                }
            },
            'plugins': ['contextmenu', 'search'],
            'search': {
                'show_only_matches': false,
                'show_only_matches_children': false,
                'fuzzy': true,
                'case_sensitive': false,
                'close_opened_onclear': false
            },
            'contextmenu': {
                'items': function(node) {
                    var original = node.original || {};
                    var a_attr = (original.a_attr || node.a_attr || {});
                    var tipo = a_attr['data-tipo'];
                    var id = a_attr['data-id'];
                    var nombre = a_attr['data-nombre'];
                    var items = {};

                    if (tipo === 'ubicacion') {
                        items.crear_equipo = {
                            label: '➕ Crear Equipo',
                            action: function(data) {
                                var inst = jQuery.jstree.reference(data.reference);
                                var n = inst.get_node(data.reference);
                                var a = (n.original && n.original.a_attr) || n.a_attr || {};
                                abrirModalCrearHijo(a['data-id'], 'ubicacion', a['data-nombre']);
                            }
                        };

                        items.crear_sub_ubicacion = {
                            label: '📁 Crear Sub-Ubicación',
                            action: function(data) {
                                var inst = jQuery.jstree.reference(data.reference);
                                var n = inst.get_node(data.reference);
                                var a = (n.original && n.original.a_attr) || n.a_attr || {};
                                abrirModalCrearSubUbicacion(a['data-id'], a['data-nombre']);
                            }
                        };
                    } else if (tipo === 'equipo') {
                        items.crear_sub_equipo = {
                            label: '➕ Crear Sub-Equipo',
                            action: function(data) {
                                var inst = jQuery.jstree.reference(data.reference);
                                var n = inst.get_node(data.reference);
                                var a = (n.original && n.original.a_attr) || n.a_attr || {};
                                abrirModalCrearHijo(a['data-id'], 'equipo', a['data-nombre']);
                            }
                        };
                    }

                    items.editar = {
                        label: '✏️ Editar',
                        action: function(data) {
                            var inst = jQuery.jstree.reference(data.reference);
                            var n = inst.get_node(data.reference);
                            var a = (n.original && n.original.a_attr) || n.a_attr || {};
                            abrirEditarNodo(a['data-tipo'], a['data-id']);
                        }
                    };

                    if (tipo === 'equipo') {
                        items.plan = {
                            label: '📋 Plan de Mantenimiento',
                            action: function(data) {
                                var inst = jQuery.jstree.reference(data.reference);
                                var n = inst.get_node(data.reference);
                                var a = (n.original && n.original.a_attr) || n.a_attr || {};
                                abrirModalCrearPlan(a['data-id'], a['data-nombre']);
                            }
                        };
                    }

                    items.historial = {
                        label: '📊 Historial OT',
                        action: function(data) {
                            var inst = jQuery.jstree.reference(data.reference);
                            var n = inst.get_node(data.reference);
                            var a = (n.original && n.original.a_attr) || n.a_attr || {};
                            verHistorial(a['data-id'], a['data-tipo']);
                        }
                    };

                    return items;
                }
            }
        });

        $arbol.on('loaded.jstree', function() {
            console.log('[jsTree] Cargado OK');
        });

        $arbol.on('show_contextmenu.jstree', function() {
            if (esVistaMovilArbol() && jQuery.vakata && jQuery.vakata.context) {
                jQuery.vakata.context.hide();
            }
        });

        $arbol.on('ready.jstree after_open.jstree', function() {
            $arbol.find('.jstree-anchor').each(function() {
                var $anchor = jQuery(this);
                if ($anchor.find('.node-actions').length) {
                    return;
                }

                var tipo = $anchor.attr('data-tipo') || '';
                var id = $anchor.attr('data-id') || '';
                var nombre = $anchor.attr('data-nombre') || $anchor.text().trim();
                var html = '';

                if (tipo === 'ubicacion') {
                    html = '<span class="node-actions">' +
                        '<button type="button" class="node-action-btn btn-add-equipo" data-id="' + id + '" data-nombre="' + nombre + '" title="Crear Equipo">+</button>' +
                        '<button type="button" class="node-action-btn btn-add-sub-ubicacion" data-id="' + id + '" data-nombre="' + nombre + '" title="Crear Sub-Ubicación">📁</button>' +
                        '</span>';
                } else if (tipo === 'equipo') {
                    html = '<span class="node-actions">' +
                        '<button type="button" class="node-action-btn btn-add-sub-equipo" data-id="' + id + '" data-nombre="' + nombre + '" title="Crear Sub-Equipo">+</button>' +
                        '</span>';
                }

                if (html) {
                    $anchor.append(html);
                }
            });
        });

        jQuery(document).on('click', '#arbol-js .btn-add-equipo', function(e) {
            e.preventDefault();
            e.stopPropagation();
            var $anchor = jQuery(this).closest('.jstree-anchor');
            var id = $anchor.attr('data-id');
            var nombre = $anchor.attr('data-nombre');
            abrirModalCrearHijo(id, 'ubicacion', nombre);
        });

        jQuery(document).on('click', '#arbol-js .btn-add-sub-ubicacion', function(e) {
            e.preventDefault();
            e.stopPropagation();
            var $anchor = jQuery(this).closest('.jstree-anchor');
            var id = $anchor.attr('data-id');
            var nombre = $anchor.attr('data-nombre');
            abrirModalCrearSubUbicacion(id, nombre);
        });

        jQuery(document).on('click', '#arbol-js .btn-add-sub-equipo', function(e) {
            e.preventDefault();
            e.stopPropagation();
            var $anchor = jQuery(this).closest('.jstree-anchor');
            var id = $anchor.attr('data-id');
            var nombre = $anchor.attr('data-nombre');
            abrirModalCrearHijo(id, 'equipo', nombre);
        });

        $arbol.on('select_node.jstree', function(e, data) {
            var original = data.node.original || {};
            var a = original.a_attr || {};
            var tipo = a['data-tipo'];
            var id = a['data-id'];
            var nombre = a['data-nombre'] || data.node.text;

            // Sincronizar estado del nodo selecionado para el flujo de edición
            nodoSeleccionado = {
                tipo: tipo,
                id: id,
                nombre: nombre,
                codigo: a['data-codigo'] || '',
                descripcion: a['data-descripcion'] || '',
                ubicacionId: a['data-ubicacion-id'] || a['data-ubicacion-padre-id'] || null,
                parentId: a['data-parent-id'] || null,
                parentNombre: a['data-parent-nombre'] || '',
                imagenUrl: a['data-foto-url'] || '',
                fabricante: a['data-fabricante'] || '',
                modelo: a['data-modelo'] || '',
                serie: a['data-serie'] || a['data-numero-serie'] || '',
                prioridad: a['data-prioridad'] || '',
                fechaAdq: a['data-fecha-adquisicion'] || '',
                horasUso: a['data-horas-uso'] || '',
                valorCompra: a['data-valor-compra'] || '',
                valorActual: a['data-valor-actual'] || '',
                direccion: a['data-direccion'] || '',
                pais: a['data-pais'] || '',
                ciudad: a['data-ciudad'] || '',
                co: a['data-co'] || ''
            };
            console.log('[jsTree] nodoSeleccionado actualizado:', nodoSeleccionado);

            var codigo = a['data-codigo'];
            var descripcion = a['data-descripcion'];
            var fotoUrl = a['data-foto-url'] || '';

            console.log('[jsTree] Nodo seleccionado:', {
                idOriginal: id,
                tipo: tipo,
                nombre: nombre,
                codigo: codigo,
                idInterno: data.node.id
            });

            var $panel = jQuery('#node-details-container');
            if (!$panel.length) {
                console.warn('[jsTree] #node-details-container no encontrado');
                return;
            }

            $panel.empty();
            var $content = jQuery('<div></div>');

            if (fotoUrl) {
                jQuery('<img>')
                    .attr({ src: fotoUrl, alt: nombre || '' })
                    .css({
                        maxWidth: '100%',
                        maxHeight: '200px',
                        borderRadius: '8px',
                        border: '1px solid #e5e7eb',
                        margin: '0 auto 12px',
                        display: 'block'
                    })
                    .on('error', function() {
                        jQuery(this).hide();
                    })
                    .appendTo($content);
            }

            var icono = tipo === 'ubicacion' ? '🏢' : '⚙️';
            jQuery('<h3></h3>')
                .css({marginTop: 0, marginBottom: '12px', color: '#0d6efd'})
                .text(icono + ' ' + (nombre || ''))
                .appendTo($content);

            function addField(label, value) {
                if (!value) return;
                jQuery('<p></p>')
                    .css({margin: '6px 0'})
                    .append(jQuery('<strong></strong>').text(label + ': '))
                    .append(document.createTextNode(value))
                    .appendTo($content);
            }

            addField('Código', codigo);

            if (tipo === 'ubicacion') {
                addField('CO', a['data-co']);
                addField('Dirección', a['data-direccion']);
                addField('Ciudad', a['data-ciudad']);
                addField('País', a['data-pais']);
            } else if (tipo === 'equipo') {
                addField('N° Activo', a['data-numero-activo'] || a['data-numero-serie'] || a['data-serie']);
                addField('N° Serie', a['data-serie'] || a['data-numero-serie']);
                addField('Centro Costo', a['data-centro-costo']);
                addField('Ubicación', a['data-ubicacion-padre-nombre']);
            }

            addField('Descripción', descripcion);

            jQuery('<hr>').css({
                margin: '16px 0',
                border: 'none',
                borderTop: '1px solid #e5e7eb'
            }).appendTo($content);

            var $actions = jQuery('<div></div>').css({ display: 'flex', flexWrap: 'wrap', gap: '8px' });

            function addButton(label, variant, handler) {
                jQuery('<button></button>')
                    .attr('type', 'button')
                    .text(label)
                    .addClass('ds-button ds-button--small ds-button--' + variant)
                    .on('click', handler)
                    .appendTo($actions);
            }

            addButton('✏️ Editar', 'primary', function() {
                if (typeof abrirEditarNodo === 'function') {
                    abrirEditarNodo(tipo, id);
                }
            });

            if (tipo === 'equipo') {
                addButton('📝 Crear Solicitud', 'info', function() {
                    window.location.href = '/solicitudes/crear/?equipo=' + id;
                });
            }

            if (tipo === 'equipo') {
                addButton('📄 Hoja de Vida', 'success', function() {
                    window.open('/Activos/hoja_vida/' + id + '/', '_blank');
                });

                addButton('📋 Plan', 'warning', function() {
                    if (typeof abrirModalCrearPlan === 'function') {
                        abrirModalCrearPlan(id, nombre || '');
                    }
                });
            }

            if (tipo === 'ubicacion') {
                addButton('📦 Descargar HVs', 'success', function() {
                    window.open('/Activos/zip_hojas_vida/' + id + '/', '_blank');
                });
            }

            addButton('📊 Historial OT', 'secondary', function() {
                if (typeof verHistorial === 'function') {
                    verHistorial(id, tipo);
                }
            });

            addButton('🗑 Eliminar', 'danger', function() {
                abrirModalEliminar(tipo, id, nombre);
            });

            $actions.appendTo($content);
            $panel.append($content);
        });

        // ============================================
        // Mobile: Long press → menú contextual
        // ============================================
        (function() {
            var $arbol = jQuery('#arbol-js');
            var LONG_PRESS_MS = 500;
            var touchTimer = null;
            var longPressTriggered = false;
            var lastTouchAt = 0;
            var lastTouchNodeId = null;
            var lastTouchPoint = null;

            function onTouchStart(e) {
                var $anchor = jQuery(e.target).closest('.jstree-anchor');
                if (!$anchor.length) return;

                var touch = e.originalEvent && e.originalEvent.touches
                    ? e.originalEvent.touches[0]
                    : (e.touches && e.touches[0]);
                if (!touch) return;

                if (touchTimer) {
                    clearTimeout(touchTimer);
                }
                longPressTriggered = false;
                lastTouchAt = Date.now();
                lastTouchNodeId = ($anchor.attr('id') || '').replace('_anchor', '');
                lastTouchPoint = { x: touch.clientX, y: touch.clientY };

                touchTimer = setTimeout(function() {
                    longPressTriggered = true;
                    if (navigator.vibrate) navigator.vibrate(30);

                    var inst = $arbol.jstree(true);
                    var nodeId = $anchor.attr('id');
                    if (!nodeId) return;

                    nodeId = nodeId.replace('_anchor', '');
                    var node = inst.get_node(nodeId);
                    if (!node) return;

                    var original = node.original || {};
                    var a = original.a_attr || {};
                    var tipo = a['data-tipo'];
                    var id = a['data-id'];
                    var nombre = a['data-nombre'] || node.text;
                    ocultarMenuNativo();
                    mostrarMenuMobile(tipo, id, nombre, lastTouchPoint.x, lastTouchPoint.y, node.id);
                }, LONG_PRESS_MS);
            }

            function onTouchEnd(e) {
                if (touchTimer) {
                    clearTimeout(touchTimer);
                    touchTimer = null;
                }
                if (longPressTriggered) {
                    e.preventDefault();
                    e.stopPropagation();
                }
            }

            function onTouchMove() {
                if (touchTimer) {
                    clearTimeout(touchTimer);
                    touchTimer = null;
                }
            }

            function ocultarMenuNativo() {
                if (jQuery.vakata && jQuery.vakata.context && typeof jQuery.vakata.context.hide === 'function') {
                    jQuery.vakata.context.hide();
                }
            }

            function mostrarMenuMobile(tipo, id, nombre, x, y, nodeId) {
                var opciones = [];

                if (tipo === 'ubicacion') {
                    opciones.push({
                        label: '🏢 Crear Equipo',
                        action: function() {
                            if (typeof abrirModalCrearHijo === 'function') {
                                abrirModalCrearHijo(id, 'ubicacion', nombre);
                            }
                        }
                    });
                    opciones.push({
                        label: '📁 Crear Sub-Ubicación',
                        action: function() {
                            if (typeof abrirModalCrearSubUbicacion === 'function') {
                                abrirModalCrearSubUbicacion(id, nombre);
                            }
                        }
                    });
                } else if (tipo === 'equipo') {
                    opciones.push({
                        label: '⚙️ Crear Sub-Equipo',
                        action: function() {
                            if (typeof abrirModalCrearHijo === 'function') {
                                abrirModalCrearHijo(id, 'equipo', nombre);
                            }
                        }
                    });
                }

                opciones.push({
                    label: '✏️ Editar',
                    action: function() {
                        if (typeof abrirEditarNodo === 'function') {
                            abrirEditarNodo(tipo, id);
                        }
                    }
                });

                if (tipo === 'equipo') {
                    opciones.push({
                        label: '📋 Plan de Mantenimiento',
                        action: function() {
                            if (typeof abrirModalCrearPlan === 'function') {
                                abrirModalCrearPlan(id, nombre);
                            }
                        }
                    });
                }

                opciones.push({
                    label: '📊 Historial OT',
                    action: function() {
                        if (typeof verHistorial === 'function') {
                            verHistorial(id, tipo);
                        }
                    }
                });

                jQuery('#menu-contextual-mobile').remove();
                var html = '<div id="menu-contextual-mobile" data-node-id="' + nodeId + '" style="' +
                    'position: fixed;' +
                    'background: white;' +
                    'border-radius: 12px;' +
                    'box-shadow: 0 4px 20px rgba(0,0,0,0.2);' +
                    'padding: 6px;' +
                    'z-index: 100000;' +
                    'min-width: 200px;' +
                    'max-width: calc(100vw - 24px);' +
                    'max-height: calc(100vh - 24px);' +
                    'overflow-y: auto;' +
                    'box-sizing: border-box;' +
                    'font-family: system-ui, sans-serif;' +
                    '">';

                opciones.forEach(function(op, idx) {
                    html += '<button type="button" data-opcion="' + idx + '" style="' +
                        'display: block;' +
                        'width: 100%;' +
                        'padding: 12px 16px;' +
                        'border: none;' +
                        'background: transparent;' +
                        'text-align: left;' +
                        'font-size: 15px;' +
                        'font-family: inherit;' +
                        'cursor: pointer;' +
                        'border-radius: 8px;' +
                        'color: #1e293b;' +
                        '">' + op.label + '</button>';
                });

                html += '</div>';
                jQuery('body').append(html);

                var menuElement = document.getElementById('menu-contextual-mobile');
                var viewportWidth = document.documentElement.clientWidth || window.innerWidth;
                var viewportHeight = document.documentElement.clientHeight || window.innerHeight;
                var maxLeft = Math.max(12, viewportWidth - menuElement.offsetWidth - 12);
                var maxTop = Math.max(12, viewportHeight - menuElement.offsetHeight - 12);
                menuElement.style.left = Math.max(12, Math.min(x, maxLeft)) + 'px';
                menuElement.style.top = Math.max(12, Math.min(y, maxTop)) + 'px';

                jQuery('#menu-contextual-mobile button').on('click', function() {
                    var idx = parseInt(jQuery(this).attr('data-opcion'), 10);
                    var opcion = opciones[idx];
                    jQuery('#menu-contextual-mobile').remove();
                    if (opcion && typeof opcion.action === 'function') {
                        opcion.action();
                    }
                });

                setTimeout(function() {
                    jQuery(document).one('touchstart click', function(ev) {
                        if (!jQuery(ev.target).closest('#menu-contextual-mobile').length) {
                            jQuery('#menu-contextual-mobile').remove();
                        }
                    });
                }, 100);
            }

            $arbol.on('contextmenu', '.jstree-anchor', function(e) {
                var recentTouch = Date.now() - lastTouchAt < 1500;
                if (!esVistaMovilArbol() && !recentTouch) return;

                e.preventDefault();
                e.stopPropagation();
                ocultarMenuNativo();

                var inst = $arbol.jstree(true);
                var anchorId = jQuery(this).attr('id');
                var node = anchorId && inst ? inst.get_node(anchorId.replace('_anchor', '')) : null;
                if (!node) return;

                if (recentTouch && lastTouchNodeId === node.id && touchTimer) {
                    clearTimeout(touchTimer);
                    touchTimer = null;
                    longPressTriggered = true;
                }

                var existingMenu = document.getElementById('menu-contextual-mobile');
                if (existingMenu && existingMenu.getAttribute('data-node-id') === String(node.id)) {
                    return;
                }

                var original = node.original || {};
                var a = original.a_attr || {};
                var touchPoint = recentTouch && lastTouchNodeId === node.id ? lastTouchPoint : null;
                var x = Number(e.clientX);
                var y = Number(e.clientY);
                if (!Number.isFinite(x) || x < 0) x = touchPoint ? touchPoint.x : 12;
                if (!Number.isFinite(y) || y < 0) y = touchPoint ? touchPoint.y : 12;

                mostrarMenuMobile(
                    a['data-tipo'],
                    a['data-id'],
                    a['data-nombre'] || node.text,
                    x,
                    y,
                    node.id
                );
            });

            $arbol.on('touchstart', '.jstree-anchor', onTouchStart);
            $arbol.on('touchend', '.jstree-anchor', onTouchEnd);
            $arbol.on('touchmove', '.jstree-anchor', onTouchMove);
        })();

        // ===== C.4.1: Búsqueda + Expandir/Colapsar =====
        jQuery(function() {
            var $arbol = jQuery('#arbol-js');
            var searchTimeout = null;

            jQuery('#arbol-search-input').on('input', function() {
                var query = jQuery(this).val();
                clearTimeout(searchTimeout);
                searchTimeout = setTimeout(function() {
                    if ($arbol.jstree(true)) {
                        $arbol.jstree('search', query);
                        console.log('[jsTree] Búsqueda:', query || '(vacío)');
                    }
                }, 250);
            });

            jQuery('#arbol-btn-expand').on('click', function() {
                if ($arbol.jstree(true)) {
                    $arbol.jstree('open_all');
                    console.log('[jsTree] Expandir todo');
                }
            });

            jQuery('#arbol-btn-collapse').on('click', function() {
                if ($arbol.jstree(true)) {
                    $arbol.jstree('close_all');
                    console.log('[jsTree] Colapsar todo');
                }
            });
        });
    }

    if (document.readyState === 'complete' || document.readyState === 'interactive') {
        initJsTree();
    } else {
        document.addEventListener('DOMContentLoaded', initJsTree);
    }
})();


    let nodoSeleccionado = null;
const ubicacionesData = (function() {
    const select = document.getElementById('ubicacion-select');
    if (!select) return [];
    return Array.from(select.options)
        .filter(function(option) { return option.value; })
        .map(function(option) { return { id: option.value, label: option.textContent.trim() }; });
})();
function getNodeAttributes(node) {
        return (node && node.original && node.original.a_attr) || (node && node.a_attr) || {};
    }

    function collectDescendantIds(tipo, nodeId) {
        const excludedIds = new Set();
        if (!nodeId || typeof jQuery === 'undefined') return excludedIds;

        const instance = jQuery('#arbol-js').jstree(true);
        const root = instance && instance.get_node(`${tipo}-${nodeId}`);
        if (!root) return excludedIds;

        function visitChildren(node) {
            (node.children || []).forEach(childId => {
                const child = instance.get_node(childId);
                if (!child) return;
                const attributes = getNodeAttributes(child);
                if (attributes['data-tipo'] === tipo && attributes['data-id']) {
                    excludedIds.add(String(attributes['data-id']));
                }
                visitChildren(child);
            });
        }

        visitChildren(root);
        return excludedIds;
    }

    function cargarOpcionesEquipoPadre(excluirId) {
        const select = document.getElementById('parent-equipo');
        const instance = typeof jQuery !== 'undefined' && jQuery('#arbol-js').jstree(true);
        if (!select) return;

        select.innerHTML = '<option value="">— Sin equipo padre —</option>';
        if (!instance) return;

        const excludedIds = collectDescendantIds('equipo', excluirId);
        if (excluirId) excludedIds.add(String(excluirId));

        function visitNode(nodeId) {
            const node = instance.get_node(nodeId);
            if (!node) return;
            const attributes = getNodeAttributes(node);
            if (attributes['data-tipo'] === 'equipo' && attributes['data-id']) {
                const id = String(attributes['data-id']);
                if (!excludedIds.has(id)) {
                    const option = document.createElement('option');
                    option.value = id;
                    option.textContent = `${attributes['data-nombre'] || node.text || 'Equipo'}${attributes['data-codigo'] ? ` (${attributes['data-codigo']})` : ''}`;
                    select.appendChild(option);
                }
            }
            (node.children || []).forEach(visitNode);
        }

        const root = instance.get_node('#');
        (root.children || []).forEach(visitNode);
    }

    function cargarOpcionesUbicacionPadre(excluirId) {
        const select = document.getElementById('parent-ubicacion-select');
        if (!select) return;

        select.innerHTML = '<option value="">— Sin ubicación padre —</option>';
        const excludedIds = collectDescendantIds('ubicacion', excluirId);
        if (excluirId) excludedIds.add(String(excluirId));

        ubicacionesData.forEach(item => {
            if (excludedIds.has(String(item.id))) return;
            const option = document.createElement('option');
            option.value = item.id;
            option.textContent = item.label;
            select.appendChild(option);
        });
    }

    function seleccionarPadreUbicacion(parentId, parentName) {
        const select = document.getElementById('parent-ubicacion-select');
        if (!select) return;

        const value = parentId ? String(parentId) : '';
        if (value && !Array.from(select.options).some(option => option.value === value)) {
            const option = document.createElement('option');
            option.value = value;
            option.textContent = parentName || value;
            select.appendChild(option);
        }
        select.value = value;
    }

    function toggleOptions() {
        const options = document.getElementById('floating-options');
        if (options) {
            options.classList.toggle('open');
        }
    }

    function cerrarMenuFlotante() {
        const options = document.getElementById('floating-options');
        if (options) {
            options.classList.remove('open');
        }
    }

    function abrirModalCrearHijo(parentId, parentType, parentName) {
        const modal = document.getElementById('modal-crear-hijo');
        const parentIdInput = document.getElementById('parent-id');
        const parentTypeInput = document.getElementById('parent-type');
        const parentSelector = document.getElementById('parent-equipo-selector');
        const parentSelect = document.getElementById('parent-equipo');
        const ubicacionSelect = document.getElementById('ubicacion-select');
        const modalTitulo = document.getElementById('modal-titulo-crear');
        const advancedSection = document.getElementById('advanced-equipo-section');
        const form = document.getElementById('form-crear-hijo');
        const submitButton = form.querySelector('button[type="submit"]');

        if (form) {
            form.reset();
        }
        parentIdInput.value = parentId || '';
        parentTypeInput.value = parentType || '';
        modalTitulo.textContent = parentName ? `Crear Equipo bajo ${parentName}` : 'Crear Equipo';
        form.action = form.dataset.urlCrear;
        if (submitButton) submitButton.textContent = 'Crear';

        if (parentType === 'equipo') {
            cargarOpcionesEquipoPadre(null);
            if (parentSelector) parentSelector.style.display = 'block';
            if (parentSelect && parentId) parentSelect.value = String(parentId);
        } else {
            if (parentSelector) parentSelector.style.display = 'none';
            if (parentSelect) parentSelect.value = '';
        }

        let ubicacionId = '';
        if (parentType === 'ubicacion' && parentId) {
            ubicacionId = parentId;
        } else if (parentType === 'equipo' && nodoSeleccionado) {
            ubicacionId = nodoSeleccionado.ubicacionId || '';
        }
        if (ubicacionSelect) ubicacionSelect.value = String(ubicacionId);

        const imagenInput = document.getElementById('imagen-hijo');
        if (imagenInput) {
            imagenInput.value = '';
            updateImageUploadLabel(imagenInput);
        }

        if (advancedSection) {
            advancedSection.removeAttribute('open');
        }

        modal.classList.add('open');
    }

    function cerrarModalCrearHijo() {
        const modal = document.getElementById('modal-crear-hijo');
        modal.classList.remove('open');
        const parentSelector = document.getElementById('parent-equipo-selector');
        if (parentSelector) parentSelector.style.display = 'none';
        const form = document.getElementById('form-crear-hijo');
        if (form) {
            form.reset();
            form.action = form.dataset.urlCrear;
            const submitButton = form.querySelector('button[type="submit"]');
            if (submitButton) submitButton.textContent = 'Crear';
        }
        const advancedSection = document.getElementById('advanced-equipo-section');
        if (advancedSection) {
            advancedSection.removeAttribute('open');
        }
    }

    function abrirModalCrearUbicacion() {
        const modal = document.getElementById('modal-crear-ubicacion');
        const parentSelect = document.getElementById('parent-ubicacion-select');
        const title = modal.querySelector('.modal-arbol-header h2');
        const advancedSection = modal.querySelector('details.modal-advanced-section');
        const form = modal.querySelector('form');
        const submitButton = form.querySelector('button[type="submit"]');
        const centroInput = document.getElementById('co-ubicacion');

        title.textContent = 'Crear Nueva Ubicación';
        if (form) {
            form.action = form.dataset.urlCrear;
            form.reset();
        }
        cargarOpcionesUbicacionPadre(null);
        if (parentSelect) parentSelect.value = '';
        if (centroInput) {
            centroInput.value = '';
        }
        if (submitButton) submitButton.textContent = 'Crear Ubicación';
        if (advancedSection) {
            advancedSection.removeAttribute('open');
        }
        modal.classList.add('open');
    }

    function abrirModalCrearSubUbicacion(parentId, parentName) {
        const modal = document.getElementById('modal-crear-ubicacion');
        const title = modal.querySelector('.modal-arbol-header h2');
        const advancedSection = modal.querySelector('details.modal-advanced-section');
        const form = modal.querySelector('form');
        const submitButton = form.querySelector('button[type="submit"]');
        const centroInput = document.getElementById('centro-operaciones-ubicacion');
        if (form) {
            form.action = form.dataset.urlCrear;
            form.reset();
        }
        cargarOpcionesUbicacionPadre(null);
        seleccionarPadreUbicacion(parentId, parentName);
        title.textContent = `Crear Sub-Ubicación dentro de ${parentName}`;
        if (centroInput) {
            centroInput.value = '';
        }
        if (submitButton) submitButton.textContent = 'Crear Ubicación';
        if (advancedSection) {
            advancedSection.removeAttribute('open');
        }
        modal.classList.add('open');
    }

    function cerrarModalCrearUbicacion() {
        const modal = document.getElementById('modal-crear-ubicacion');
        modal.classList.remove('open');
        const form = modal.querySelector('form');
        const submitButton = form ? form.querySelector('button[type="submit"]') : null;
        if (form) {
            form.action = form.dataset.urlCrear;
            form.reset();
        }
        if (submitButton) {
            submitButton.textContent = 'Crear Ubicación';
        }
        const advancedSection = modal.querySelector('details.modal-advanced-section');
        if (advancedSection) {
            advancedSection.removeAttribute('open');
        }
    }

    function updateImageUploadLabel(input) {
        const filenameSpan = document.getElementById(`${input.id}-filename`);
        const previewImg = document.getElementById(`${input.id}-preview`);
        const previewText = input.closest('.upload-label')?.querySelector('.upload-text');
        const previewSubtext = input.closest('.upload-label')?.querySelector('.upload-subtext');

        if (filenameSpan) {
            if (input.files && input.files.length) {
                filenameSpan.textContent = input.files[0].name;
                filenameSpan.style.display = 'block';
            } else {
                filenameSpan.textContent = '';
                filenameSpan.style.display = 'none';
            }
        }

        if (previewImg) {
            if (input.files && input.files[0]) {
                const reader = new FileReader();
                reader.onload = function(e) {
                    previewImg.src = e.target.result;
                    previewImg.style.display = 'block';
                };
                reader.readAsDataURL(input.files[0]);
                if (previewText) previewText.textContent = 'Vista previa';
                if (previewSubtext) previewSubtext.textContent = 'Cambia la imagen si quieres';
            } else {
                previewImg.src = '';
                previewImg.style.display = 'none';
                if (previewText) previewText.textContent = input.id === 'imagen-hijo' ? 'Foto del equipo' : 'Foto de ubicación';
                if (previewSubtext) previewSubtext.textContent = 'Haz clic para cargar';
            }
        }
    }

    function crearHijoDinamico(event) {
        event.preventDefault();
        const form = document.getElementById('form-crear-hijo');
        const parentSelect = document.getElementById('parent-equipo');
        const parentIdInput = document.getElementById('parent-id');
        const parentTypeInput = document.getElementById('parent-type');
        if (parentSelect && parentSelect.value) {
            parentIdInput.value = parentSelect.value;
            parentTypeInput.value = 'equipo';
        } else if (parentTypeInput.value === 'equipo') {
            parentIdInput.value = '';
            parentTypeInput.value = '';
        }
        if (!form.reportValidity()) return;
        form.submit();
    }

    function crearUbicacionDinamica(event) {
        event.preventDefault();
        const advancedSection = event.target.querySelector('details.modal-advanced-section');
        if (advancedSection) {
            advancedSection.removeAttribute('open');
        }
        event.target.submit();
    }

    function abrirModalCrearPlan(equipoId, nombreEquipo) {
        // Redirigir a la vista de crear plan
        window.location.href = `/Gestion_ot/planes/crear/?equipo_id=${equipoId}`;
    }

    function abrirModalCrearEquipo(parentId, parentType, parentName) {
        abrirModalCrearHijo(parentId, parentType, parentName);
    }

    function abrirModalEditarEquipo(id) {
        const selectedId = String(nodoSeleccionado && nodoSeleccionado.id !== undefined ? nodoSeleccionado.id : '');
        if (!nodoSeleccionado || selectedId !== String(id)) {
            return;
        }
        const modal = document.getElementById('modal-crear-hijo');
        const form = document.getElementById('form-crear-hijo');
        const modalTitulo = document.getElementById('modal-titulo-crear');
        const parentSelector = document.getElementById('parent-equipo-selector');
        const parentSelect = document.getElementById('parent-equipo');
        const ubicacionSelect = document.getElementById('ubicacion-select');
        const advancedSection = document.getElementById('advanced-equipo-section');
        const submitButton = form.querySelector('button[type="submit"]');

        form.action = `/Activos/editar_equipo/${id}/`;
        if (submitButton) submitButton.textContent = 'Actualizar';
        modalTitulo.textContent = `Editar Equipo: ${nodoSeleccionado.nombre}`;

        cargarOpcionesEquipoPadre(id);
        if (parentSelect) {
            const currentParentId = nodoSeleccionado.parentId || '';
            if (currentParentId && !Array.from(parentSelect.options).some(option => option.value === String(currentParentId))) {
                const option = document.createElement('option');
                option.value = String(currentParentId);
                option.textContent = nodoSeleccionado.parentNombre || `Equipo ${currentParentId}`;
                parentSelect.appendChild(option);
            }
            parentSelect.value = String(currentParentId);
        }
        if (parentSelector) parentSelector.style.display = 'none';

        document.getElementById('nombre-hijo').value = nodoSeleccionado.nombre || '';
        document.getElementById('codigo-hijo').value = nodoSeleccionado.codigo || '';
        if (ubicacionSelect) ubicacionSelect.value = nodoSeleccionado.ubicacionId || '';
        document.getElementById('descripcion-hijo').value = nodoSeleccionado.descripcion || '';
        document.getElementById('fabricante-hijo').value = nodoSeleccionado.fabricante || '';
        document.getElementById('modelo-hijo').value = nodoSeleccionado.modelo || '';
        document.getElementById('serie-hijo').value = nodoSeleccionado.serie || '';
        document.getElementById('prioridad-hijo').value = nodoSeleccionado.prioridad || '';
        document.getElementById('fecha-adquisicion-hijo').value = nodoSeleccionado.fechaAdq || '';
        document.getElementById('horas-uso-hijo').value = nodoSeleccionado.horasUso || '';
        document.getElementById('valor-compra-hijo').value = nodoSeleccionado.valorCompra || '';
        document.getElementById('valor-actual-hijo').value = nodoSeleccionado.valorActual || '';
        const imagenInput = document.getElementById('imagen-hijo');
        if (imagenInput) {
            imagenInput.value = '';
            updateImageUploadLabel(imagenInput);
        }

        if (advancedSection) {
            advancedSection.setAttribute('open', '');
        }

        modal.classList.add('open');
    }

    function abrirModalEditarUbicacion(id) {
        const selectedId = String(nodoSeleccionado && nodoSeleccionado.id !== undefined ? nodoSeleccionado.id : '');
        if (!nodoSeleccionado || selectedId !== String(id)) {
            return;
        }
        const modal = document.getElementById('modal-crear-ubicacion');
        const form = modal.querySelector('form');
        const title = modal.querySelector('.modal-arbol-header h2');
        const advancedSection = modal.querySelector('details.modal-advanced-section');
        const submitButton = form.querySelector('button[type="submit"]');
        const centroInput = document.getElementById('co-ubicacion');

        form.action = `/Activos/editar_ubicacion/${id}/`;
        if (submitButton) submitButton.textContent = 'Actualizar Ubicación';
        title.textContent = `Editar Ubicación: ${nodoSeleccionado.nombre}`;
        cargarOpcionesUbicacionPadre(id);
        const parentId = nodoSeleccionado.parentId || '';
        seleccionarPadreUbicacion(parentId, nodoSeleccionado.parentNombre || '');

        form.querySelector('input[name="nombre"]').value = nodoSeleccionado.nombre || '';
        form.querySelector('input[name="codigo"]').value = nodoSeleccionado.codigo || '';
        form.querySelector('textarea[name="descripcion"]').value = nodoSeleccionado.descripcion || '';
        form.querySelector('input[name="direccion"]').value = nodoSeleccionado.direccion || '';
        form.querySelector('input[name="pais"]').value = nodoSeleccionado.pais || '';
        form.querySelector('input[name="ciudad"]').value = nodoSeleccionado.ciudad || '';
        if (centroInput) {
            centroInput.value = nodoSeleccionado.co || '';
        }

        if (advancedSection) {
            advancedSection.setAttribute('open', '');
        }

        modal.classList.add('open');
    }

    function abrirEditarNodo(tipo, id) {
        if (tipo === 'equipo') {
            abrirModalEditarEquipo(id);
        } else if (tipo === 'ubicacion') {
            abrirModalEditarUbicacion(id);
        }
    }

    function verHistorial(id, tipo) {
        const params = new URLSearchParams();
        if (tipo === 'equipo') {
            params.set('equipo_id', id);
        } else if (tipo === 'ubicacion') {
            params.set('ubicacion_id', id);
        }
        window.location.href = `/Gestion_ot/listar_ot/?${params.toString()}`;
    }

    function abrirModalEliminar(tipo, id, nombre) {
        if (tipo !== 'equipo' && tipo !== 'ubicacion') return;

        const modal = document.getElementById('modal-eliminar');
        const form = document.getElementById('form-eliminar');
        const nombreSpan = document.getElementById('eliminar-nombre');
        if (!modal || !form || !nombreSpan) return;

        nombreSpan.textContent = nombre || '';
        form.action = tipo === 'equipo'
            ? `/Activos/eliminar_equipo/${id}/`
            : `/Activos/eliminar_ubicacion/${id}/`;
        modal.classList.add('open');
    }

    function cerrarModalEliminar() {
        const modal = document.getElementById('modal-eliminar');
        if (modal) modal.classList.remove('open');
    }

    // Cerrar modales al hacer click fuera
    document.addEventListener('click', function(event) {
        const modalHijo = document.getElementById('modal-crear-hijo');
        const modalUbicacion = document.getElementById('modal-crear-ubicacion');
        const modalEliminar = document.getElementById('modal-eliminar');

        if (event.target === modalHijo) {
            cerrarModalCrearHijo();
        }
        if (event.target === modalUbicacion) {
            cerrarModalCrearUbicacion();
        }
        if (event.target === modalEliminar) {
            cerrarModalEliminar();
        }
    });

    // Cerrar floating options al hacer click en otro lado
    document.addEventListener('click', function(event) {
        const floatingOptions = document.getElementById('floating-options');
        const floatingButton = document.querySelector('.floating-button');

        if (floatingOptions && floatingButton && event.target !== floatingButton && !floatingButton.contains(event.target)) {
            if (!floatingOptions.contains(event.target)) {
                floatingOptions.classList.remove('open');
            }
        }
    });

window.abrirModalCrearHijo = abrirModalCrearHijo;
window.cerrarModalCrearHijo = cerrarModalCrearHijo;
window.crearHijoDinamico = crearHijoDinamico;
window.updateImageUploadLabel = updateImageUploadLabel;
window.abrirModalCrearUbicacion = abrirModalCrearUbicacion;
window.cerrarModalCrearUbicacion = cerrarModalCrearUbicacion;
window.crearUbicacionDinamica = crearUbicacionDinamica;
window.abrirModalCrearSubUbicacion = abrirModalCrearSubUbicacion;
window.abrirModalEliminar = abrirModalEliminar;
window.cerrarModalEliminar = cerrarModalEliminar;
window.toggleOptions = toggleOptions;
window.cerrarMenuFlotante = cerrarMenuFlotante;
window.abrirModalEditarEquipo = abrirModalEditarEquipo;
window.abrirModalEditarUbicacion = abrirModalEditarUbicacion;
window.abrirEditarNodo = abrirEditarNodo;
window.verHistorial = verHistorial;
window.abrirModalCrearPlan = abrirModalCrearPlan;
window.abrirModalCrearEquipo = abrirModalCrearEquipo;