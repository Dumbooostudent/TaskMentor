
document.addEventListener("DOMContentLoaded", function () {

    // ==========================================
    // 1. DARK / LIGHT THEME
    // ==========================================

    const themeButton = document.getElementById("themeToggle");
    const body = document.body;

    // Use the same storage key throughout the app.
    const savedTheme = localStorage.getItem("taskmentor-theme") || "light";

    function applyTheme(theme) {

        const isDark = theme === "dark";

        // Dashboard theme class
        body.classList.toggle("tm-dark-dashboard", isDark);

        // Keep compatibility with existing pages using dark-mode
        body.classList.toggle("dark-mode", isDark);

        // Update the theme button label (the sun / moon icon switches in CSS)
        if (themeButton) {

            themeButton.setAttribute(
                "aria-label",
                isDark ? "Switch to light mode" : "Switch to dark mode"
            );

            themeButton.setAttribute(
                "title",
                isDark ? "Switch to light mode" : "Switch to dark mode"
            );
        }
    }

    // Apply saved theme when page opens
    applyTheme(savedTheme);

    // Theme button click
    if (themeButton) {

        themeButton.addEventListener("click", function () {

            const nextTheme = body.classList.contains("tm-dark-dashboard")
                ? "light"
                : "dark";

            localStorage.setItem("taskmentor-theme", nextTheme);

            applyTheme(nextTheme);

        });

    }


    // ==========================================
    // 2. GOOGLE-STYLE PROFILE MENU
    // ==========================================

    const profileButton = document.getElementById("tmProfileButton");
    const profilePanel = document.getElementById("tmProfilePanel");

    if (profileButton && profilePanel) {

        // Open / close profile panel
        profileButton.addEventListener("click", function (event) {

            event.stopPropagation();

            const isOpening = profilePanel.hidden;

            profilePanel.hidden = !isOpening;

            profileButton.setAttribute(
                "aria-expanded",
                String(isOpening)
            );

        });

        // Change Account: expand / collapse the list of linked accounts
        const switchToggle = document.getElementById("tmSwitchToggle");
        const accountList = document.getElementById("tmAccountList");

        if (switchToggle && accountList) {

            switchToggle.addEventListener("click", function () {

                const isOpening = accountList.hidden;

                accountList.hidden = !isOpening;

                switchToggle.setAttribute(
                    "aria-expanded",
                    String(isOpening)
                );

                switchToggle.classList.toggle("is-open", isOpening);

            });

        }

        // Clicking inside the profile box should not close it
        profilePanel.addEventListener("click", function (event) {

            event.stopPropagation();

        });

        // Close when clicking anywhere outside
        document.addEventListener("click", function () {

            profilePanel.hidden = true;

            profileButton.setAttribute(
                "aria-expanded",
                "false"
            );

        });

        // Close with Escape key
        document.addEventListener("keydown", function (event) {

            if (event.key === "Escape") {

                profilePanel.hidden = true;

                profileButton.setAttribute(
                    "aria-expanded",
                    "false"
                );

                profileButton.focus();

            }

        });

    }


    // ==========================================
    // 3. FLOATING CREATE TASK SHORTCUT
    // ==========================================

    const floatingButton = document.getElementById("tmFloatingCreate");
    const createSection = document.getElementById("create-task");

    if (floatingButton && createSection) {

        floatingButton.addEventListener("click", function (event) {

            event.preventDefault();

            // Smoothly scroll to Create Task section
            createSection.scrollIntoView({

                behavior: "smooth",

                block: "start"

            });

            // Focus on task title after scrolling
            const titleInput = createSection.querySelector(
                'input[name="title"]'
            );

            if (titleInput) {

                setTimeout(function () {

                    titleInput.focus({
                        preventScroll: true
                    });

                }, 450);

            }

        });

    }


    // ==========================================
    // 4. TASK FORM VALIDATION
    // ==========================================

    const taskForm = document.querySelector(".create-form");

    if (taskForm) {

        taskForm.addEventListener("submit", function (event) {

            const titleInput = taskForm.querySelector(
                'input[name="title"]'
            );

            if (!titleInput || !titleInput.value.trim()) {

                event.preventDefault();

                alert("Please enter a task title.");

                if (titleInput) {
                    titleInput.focus();
                }

            }

        });

    }


    // ==========================================
    // 5. DELETE CONFIRMATION
    // ==========================================

    window.confirmDelete = function () {

        return confirm(
            "Are you sure you want to delete this task?"
        );

    };


    // ==========================================
    // 6. SMOOTH INTERNAL PAGE LINKS
    // ==========================================

    document.querySelectorAll('a[href^="#"]').forEach(function (link) {

        link.addEventListener("click", function (event) {

            const targetId = link.getAttribute("href");

            if (!targetId || targetId === "#") {
                return;
            }

            const targetElement = document.querySelector(targetId);

            if (targetElement) {

                event.preventDefault();

                targetElement.scrollIntoView({

                    behavior: "smooth",

                    block: "start"

                });

            }

        });

    });

});
