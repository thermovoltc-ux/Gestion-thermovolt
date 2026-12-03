

// Agregar la clase 'hovered' al elemento seleccionado
function activeLink() {
    list.forEach((item) => {
        item.classList.remove("hovered");
    });
    this.classList.add("hovered");
}

// Menú Toggle: mostrar y ocultar el menú de navegación
const toggle = document.querySelector(".toggle");
const navigation = document.querySelector(".navigation");
const main = document.querySelector(".main");
const overlay = document.querySelector(".overlay");
const navGroups = Array.from(document.querySelectorAll(".navigation [data-nav-group]"));
const navGroupButtons = Array.from(document.querySelectorAll(".navigation .nav-group-toggle"));
const navLinks = Array.from(
    navigation.querySelectorAll(".nav-item > a[href], .nav-group-panel a[href]")
);

function setNavGroupExpanded(group, expanded) {
    const button = group.querySelector(".nav-group-toggle");
    const panel = group.querySelector(".nav-group-panel");
    if (!button || !panel) return;

    if (expanded && group.dataset.navAccordion === "primary") {
        navGroups.forEach((otherGroup) => {
            if (otherGroup !== group && otherGroup.dataset.navAccordion === "primary") {
                setNavGroupExpanded(otherGroup, false);
            }
        });
    }

    group.classList.toggle("active", expanded);
    button.setAttribute("aria-expanded", String(expanded));
    panel.setAttribute("aria-hidden", String(!expanded));
    panel.inert = !expanded;

    if (!expanded) {
        group.querySelectorAll("[data-nav-group]").forEach((nestedGroup) => {
            nestedGroup.classList.remove("active");
            const nestedButton = nestedGroup.querySelector(".nav-group-toggle");
            const nestedPanel = nestedGroup.querySelector(".nav-group-panel");
            if (nestedButton) nestedButton.setAttribute("aria-expanded", "false");
            if (nestedPanel) {
                nestedPanel.setAttribute("aria-hidden", "true");
                nestedPanel.inert = true;
            }
        });
    }
}

function markCurrentNavLink() {
    const currentPath = window.location.pathname.replace(/\/+$/, "") || "/";
    let currentLink = null;
    let currentLinkPathLength = -1;

    navLinks.forEach((link) => {
        const linkPath = new URL(link.href, window.location.href).pathname.replace(/\/+$/, "") || "/";
        const matchesPath = currentPath === linkPath || currentPath.startsWith(`${linkPath}/`);
        if (matchesPath && linkPath.length > currentLinkPathLength) {
            currentLink = link;
            currentLinkPathLength = linkPath.length;
        }
    });

    if (currentLink) currentLink.classList.add("active");
}

function openNavigation() {
    navigation.inert = false;
    navigation.setAttribute("aria-hidden", "false");
    navigation.classList.add("active");
    main.classList.add("active");
    overlay.classList.add("active");
    toggle.setAttribute("aria-expanded", "true");
    toggle.setAttribute("aria-label", "Cerrar menú de navegación");
}

function closeNavigation() {
    navigation.classList.remove("active");
    main.classList.remove("active");
    overlay.classList.remove("active");
    navigation.inert = true;
    navigation.setAttribute("aria-hidden", "true");
    toggle.setAttribute("aria-expanded", "false");
    toggle.setAttribute("aria-label", "Abrir menú de navegación");
    navGroups.forEach((group) => setNavGroupExpanded(group, false));
}

toggle.onclick = function () {
    if (navigation.classList.contains("active")) {
        closeNavigation();
    } else {
        openNavigation();
    }
};

// Cerrar el menú si se hace clic en el overlay
overlay.onclick = function (event) {
    closeNavigation();
    event.stopPropagation();
};

// Cerrar el menú si se hace clic fuera de él (en el contenido principal)
document.addEventListener("click", function (event) {
    if (!navigation.contains(event.target) && !toggle.contains(event.target) && !overlay.contains(event.target)) {
        closeNavigation();
    }
});

// Dropdown del usuario
const userIcon = document.querySelector(".user-icon");
const userDropdown = document.getElementById("user-dropdown-content");

if (userIcon && userDropdown) {
    userIcon.addEventListener("click", function(event) {
        event.stopPropagation();
        const isVisible = userDropdown.style.display === "block";
        userDropdown.style.display = isVisible ? "none" : "block";
    });

    // Cerrar dropdown si se hace clic fuera
    document.addEventListener("click", function(event) {
        if (!userIcon.contains(event.target) && !userDropdown.contains(event.target)) {
            userDropdown.style.display = "none";
        }
    });
}

navGroupButtons.forEach((button) => {
    button.addEventListener("click", function (event) {
        event.preventDefault();
        event.stopPropagation();
        const group = this.closest("[data-nav-group]");
        if (group) {
            setNavGroupExpanded(group, !group.classList.contains("active"));
        }
    });
});

markCurrentNavLink();

// Asegurar que los enlaces del submenu naveguen correctamente
const submenuNavLinks = document.querySelectorAll(".navigation .submenu li a");
submenuNavLinks.forEach((link) => {
    link.addEventListener("click", function (event) {
        event.stopPropagation();
        const href = this.getAttribute('href');
        if (href && href !== '#') {
            window.location.href = href;
        }
    });
});
