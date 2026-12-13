document.addEventListener('DOMContentLoaded', function () {
    document.querySelectorAll('[data-quick-purchase-form]').forEach(function (form) {
        const product = form.querySelector('[name="producto"]');
        const newName = form.querySelector('[name="nombre_producto"]');
        if (!product || !newName) return;

        function synchronizeProductFields() {
            const existingProductSelected = Boolean(product.value);
            newName.disabled = existingProductSelected;
            newName.required = !existingProductSelected;
            if (existingProductSelected) newName.value = '';
        }

        product.addEventListener('change', synchronizeProductFields);
        synchronizeProductFields();
    });
});
