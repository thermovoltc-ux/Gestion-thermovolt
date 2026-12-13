document.addEventListener('DOMContentLoaded', function () {
    const dataElement = document.getElementById('stock-productos-por-bodega');
    if (!dataElement) return;
    const stockByProductAndWarehouse = JSON.parse(dataElement.textContent);

    document.querySelectorAll('[data-stock-picker]').forEach(function (container) {
        const product = container.querySelector('[name="producto_almacen"]');
        const warehouse = container.querySelector('[name="bodega_origen"]');
        const output = container.querySelector('[data-stock-output]');
        if (!product || !warehouse || !output) return;

        function updateStock() {
            const productStocks = stockByProductAndWarehouse[product.value] || {};
            if (!product.value) {
                output.textContent = 'Selecciona un producto para consultar existencias.';
                return;
            }
            if (warehouse.value) {
                const selected = warehouse.selectedOptions[0];
                const stock = productStocks[warehouse.value] || '0';
                output.textContent = `Disponible en ${selected.textContent.trim()}: ${Number(stock).toLocaleString('es-CO')}.`;
                return;
            }

            const options = Array.from(warehouse.options);
            const bag = options.find(option => /malet[ií]n/i.test(option.textContent));
            const principal = options.find(option => /bodega principal/i.test(option.textContent));
            const bagStock = bag ? productStocks[bag.value] || '0' : null;
            const principalStock = principal ? productStocks[principal.value] || '0' : '0';
            output.textContent = bag
                ? `Maletín asignado: ${Number(bagStock).toLocaleString('es-CO')}; Bodega Principal: ${Number(principalStock).toLocaleString('es-CO')}.`
                : `Bodega Principal: ${Number(principalStock).toLocaleString('es-CO')}.`;
        }

        product.addEventListener('change', updateStock);
        warehouse.addEventListener('change', updateStock);
        updateStock();
    });
});
