/* PhotoShell UI - frontend logic */

document.addEventListener("DOMContentLoaded", function() {
    var form           = document.getElementById("workflow-form");
    var photoDirInput  = document.getElementById("photo_dir");
    var btnRun         = document.getElementById("btn-run");
    var btnCancel      = document.getElementById("btn-cancel");
    var btnBrowse      = document.getElementById("btn-browse");
    var btnValidate    = document.getElementById("btn-validate");
    var btnValidateWf  = document.getElementById("btn-validate-workflow");
    var validationResult = document.getElementById("validation-result");
    var advisoryPanel  = document.getElementById("advisory-panel");
    var folderStatus   = document.getElementById("folder-status");
    var folderMetaStats = document.getElementById("folder-meta-stats");
    var logPanel       = document.getElementById("log-panel");
    var progressBar    = document.getElementById("pipeline-progress");
    var stepsContainer = document.getElementById("pipeline-steps");
    var inspectorPanel = document.getElementById("inspector-panel");
    var inspectorTitle = document.getElementById("inspector-title");
    var inspectorContent = document.getElementById("inspector-content");

    // Folder browser modal elements
    var browserModal     = new bootstrap.Modal(document.getElementById("folderBrowserModal"));
    var browserPathInput = document.getElementById("browser-path-input");
    var browserGoBtn     = document.getElementById("browser-go-btn");
    var browserList      = document.getElementById("browser-list");
    var browserSelectBtn = document.getElementById("browser-select-btn");

    // Docs modal elements
    var docsModalEl  = document.getElementById("docsModal");
    var docsModal    = new bootstrap.Modal(docsModalEl);
    var docsTitle    = document.getElementById("docs-modal-title");
    var docsLoading  = document.getElementById("docs-loading");
    var docsContent  = document.getElementById("docs-content");

    // Photo thumbnail grid elements
    var photoThumbsContainer = document.getElementById("photo-thumbs");
    var photoThumbsHeader = document.getElementById("photo-thumbs-header");
    var photoThumbsGrid = document.getElementById("photo-thumbs-grid");
    var photoThumbsFooter = document.getElementById("photo-thumbs-footer");

    var currentJobId = null;
    var pollTimer    = null;
    var folderValid  = false;
    var validateTimer = null;
    var pendingMermaidDivs = null; // mermaid divs waiting for modal shown event
    var orderOverride = false; // user acknowledged ordering concerns

    // Thumbnail grid state
    var currentThumbPath = "";
    var currentThumbPage = 1;
    var thumbFiles = [];   // all loaded file objects for preview modal
    var thumbObserver = null;

    // Streaming log state
    var logOffset = 0;
    var logLineCount = 0;
    var logAutoScroll = true;

    // Map view state
    var mapInstance = null;
    var mapMarkers = null;
    var mapInitialized = false;
    var currentMapPath = "";
    var cameraColorMap = {};
    var cameraColorIndex = 0;

    // Content view state
    var activeContentView = "thumbs";
    var contentViewTabs = document.getElementById("content-view-tabs");

    // Multi-folder project mode state
    var detectedSubfolders = [];
    var detectedPhotoCount = 0;

    // Blur view state
    var blurScenes = [];
    var currentBlurScene = 0;
    var blurSliderDragging = false;

    // ---- Notification sounds (Web Audio API — no external files) ----

    function playSuccessSound() {
        try {
            var ctx = new (window.AudioContext || window.webkitAudioContext)();
            // Ascending two-note chime: C5 → E5
            [523.25, 659.25].forEach(function(freq, i) {
                var osc = ctx.createOscillator();
                var gain = ctx.createGain();
                osc.type = "sine";
                osc.frequency.value = freq;
                gain.gain.setValueAtTime(0.15, ctx.currentTime + i * 0.15);
                gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + i * 0.15 + 0.4);
                osc.connect(gain);
                gain.connect(ctx.destination);
                osc.start(ctx.currentTime + i * 0.15);
                osc.stop(ctx.currentTime + i * 0.15 + 0.4);
            });
            setTimeout(function() { ctx.close(); }, 1000);
        } catch(e) { /* Audio not available */ }
    }

    function playErrorSound() {
        try {
            var ctx = new (window.AudioContext || window.webkitAudioContext)();
            // Descending two-note: E4 → C4
            [329.63, 261.63].forEach(function(freq, i) {
                var osc = ctx.createOscillator();
                var gain = ctx.createGain();
                osc.type = "triangle";
                osc.frequency.value = freq;
                gain.gain.setValueAtTime(0.18, ctx.currentTime + i * 0.2);
                gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + i * 0.2 + 0.35);
                osc.connect(gain);
                gain.connect(ctx.destination);
                osc.start(ctx.currentTime + i * 0.2);
                osc.stop(ctx.currentTime + i * 0.2 + 0.35);
            });
            setTimeout(function() { ctx.close(); }, 1000);
        } catch(e) { /* Audio not available */ }
    }

    // ---- Initialize Bootstrap popovers for info tooltips ----

    document.querySelectorAll(".step-tooltip").forEach(function(el) {
        new bootstrap.Popover(el, {
            container: "body",
            placement: "top",
            html: false
        });
    });

    // ---- Documentation modal links ----

    document.querySelectorAll(".step-docs-link").forEach(function(el) {
        el.addEventListener("click", function(e) {
            e.stopPropagation();
            var docKey = el.dataset.doc;
            openDocsModal(docKey);
        });
    });

    function renderPendingMermaid() {
        if (!pendingMermaidDivs || pendingMermaidDivs.length === 0) return;
        var divs = pendingMermaidDivs;
        pendingMermaidDivs = null;
        mermaid.run({ nodes: divs }).catch(function(e) {
            console.warn("Mermaid rendering error:", e);
        });
    }

    // When the modal is fully visible (animation done), render mermaid
    docsModalEl.addEventListener("shown.bs.modal", function() {
        renderPendingMermaid();
    });

    function openDocsModal(docKey) {
        pendingMermaidDivs = null;
        docsLoading.style.display = "block";
        docsContent.innerHTML = "";
        docsContent.style.display = "none";
        docsTitle.innerHTML = '';
        var loadIcon = document.createElement('i');
        loadIcon.className = 'bi bi-book';
        docsTitle.appendChild(loadIcon);
        docsTitle.appendChild(document.createTextNode(' Loading...'));
        docsModal.show();

        fetch("/api/docs/" + encodeURIComponent(docKey))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) {
                    docsLoading.style.display = "none";
                    docsContent.style.display = "block";
                    docsContent.innerHTML = '';
                    var errDiv = document.createElement('div');
                    errDiv.className = 'text-danger';
                    errDiv.textContent = 'Error: ' + data.error;
                    docsContent.appendChild(errDiv);
                    return;
                }

                docsTitle.innerHTML = '';
                var icon = document.createElement('i');
                icon.className = 'bi bi-book';
                docsTitle.appendChild(icon);
                docsTitle.appendChild(document.createTextNode(' ' + data.filename));

                // Let marked parse everything normally (mermaid blocks become
                // <pre><code class="language-mermaid">...</code></pre>)
                var html = marked.parse(data.content);
                docsLoading.style.display = "none";
                docsContent.innerHTML = html;
                docsContent.style.display = "block";

                // Find code blocks that marked tagged as language-mermaid,
                // replace the <pre> with a <div class="mermaid"> containing
                // the decoded text, then let mermaid render them.
                var codeBlocks = docsContent.querySelectorAll('code.language-mermaid');
                var mermaidDivs = [];
                for (var i = 0; i < codeBlocks.length; i++) {
                    var pre = codeBlocks[i].closest("pre");
                    if (!pre) continue;
                    // textContent automatically decodes &lt; &gt; &amp; etc.
                    var raw = codeBlocks[i].textContent;
                    var div = document.createElement("div");
                    div.className = "mermaid";
                    div.textContent = raw;
                    pre.parentNode.replaceChild(div, pre);
                    mermaidDivs.push(div);
                }

                if (mermaidDivs.length > 0) {
                    // Check if modal is already fully visible
                    if (docsModalEl.classList.contains("show")) {
                        // Modal already shown, render immediately
                        mermaid.run({ nodes: mermaidDivs }).catch(function(e) {
                            console.warn("Mermaid rendering error:", e);
                        });
                    } else {
                        // Modal still animating, defer until shown
                        pendingMermaidDivs = mermaidDivs;
                    }
                }

                // Wire up internal doc links (open another doc in the same modal)
                docsContent.querySelectorAll(".docs-internal-link").forEach(function(link) {
                    link.addEventListener("click", function(ev) {
                        ev.preventDefault();
                        var targetDoc = link.getAttribute("data-doc");
                        if (targetDoc) openDocsModal(targetDoc);
                    });
                });
            })
            .catch(function(err) {
                docsLoading.style.display = "none";
                docsContent.style.display = "block";
                docsContent.innerHTML = '';
                var errDiv = document.createElement('div');
                errDiv.className = 'text-danger';
                errDiv.textContent = 'Failed to load documentation: ' + err;
                docsContent.appendChild(errDiv);
            });
    }

    // ---- Step sequencing and order validation ----

    var STEP_RECOMMENDED_ORDER = {
        "enable_photofolders":     0,
        "enable_sync_exif":        1,
        "enable_gps_gap_fill":     2,
        "enable_gps_set_loc":      3,
        "enable_extract_summary":  4,
        "enable_annotate_desc":    5,
        "enable_annotate_kw":      6,
        "enable_annotate_hl":      7,
        "enable_metadata_consistency": 8,
        "enable_blur":             9,
        "enable_geo_rename":      10,
        "enable_gopro":           11,
        "enable_metadata_replace":   12,
        "enable_metadata_copyright": 13,
        "enable_catalog_update":  14,
        "enable_contact_sheet":   15,
        "enable_stock_compliance": 16,
        "enable_scrub":           17
    };

    var STEP_LABELS = {
        "enable_photofolders":    "Create Project Folders",
        "enable_sync_exif":       "Sync EXIF & Rename",
        "enable_gps_gap_fill":    "GPS Gap Fill",
        "enable_gps_set_loc":     "Set GPS Location",
        "enable_extract_summary": "Extract Photo Summary",
        "enable_annotate_desc":   "Annotate - Description",
        "enable_annotate_kw":     "Annotate - Keywords",
        "enable_annotate_hl":     "Annotate - Headline",
        "enable_blur":            "Detect Blurry Photos",
        "enable_geo_rename":      "Geo Rename Photos",
        "enable_gopro":           "GoPro Geo Rename",
        "enable_metadata_replace":   "Metadata Replace",
        "enable_metadata_copyright": "Copyright / Creator",
        "enable_metadata_consistency": "Consistency Audit",
        "enable_catalog_update":  "Update Catalog",
        "enable_contact_sheet":   "Contact Sheet",
        "enable_stock_compliance": "Stock Compliance",
        "enable_scrub":           "Scrub Metadata"
    };

    // Map step keys to config panel IDs
    var STEP_CONFIG_MAP = {
        "enable_photofolders":    "config-pf",
        "enable_sync_exif":       "config-sync",
        "enable_gps_gap_fill":    "config-gps",
        "enable_gps_set_loc":     "config-gps-set",
        "enable_extract_summary": "config-summary",
        "enable_annotate_desc":   "config-desc",
        "enable_annotate_kw":     "config-kw",
        "enable_annotate_hl":     "config-hl",
        "enable_blur":            "config-blur",
        "enable_geo_rename":      "config-geo",
        "enable_gopro":           "config-gopro",
        "enable_metadata_replace":   "config-mreplace",
        "enable_metadata_copyright": "config-mcopy",
        "enable_metadata_consistency": "config-mcon",
        "enable_catalog_update":  "config-catupd",
        "enable_contact_sheet":   "config-cs",
        "enable_stock_compliance": "config-stockchk",
        "enable_scrub":           "config-scrub"
    };

    // Map sidebar data-step attribute to step keys
    var SIDEBAR_STEP_MAP = {
        "pf":      "enable_photofolders",
        "sync":    "enable_sync_exif",
        "gps":     "enable_gps_gap_fill",
        "gps_set": "enable_gps_set_loc",
        "summary": "enable_extract_summary",
        "desc":    "enable_annotate_desc",
        "kw":      "enable_annotate_kw",
        "hl":      "enable_annotate_hl",
        "blur":    "enable_blur",
        "geo":     "enable_geo_rename",
        "gopro":   "enable_gopro",
        "mreplace":"enable_metadata_replace",
        "mcopy":   "enable_metadata_copyright",
        "mcon":    "enable_metadata_consistency",
        "catupd":  "enable_catalog_update",
        "cs":      "enable_contact_sheet",
        "stockchk":"enable_stock_compliance",
        "scrub":   "enable_scrub"
    };

    var ORDER_RULES = [
        {
            before: "enable_sync_exif",
            after: "enable_gps_gap_fill",
            reason: "Sync EXIF copies metadata from originals to exports. GPS Gap Fill needs the synced timestamps to find donor photos."
        },
        {
            before: "enable_sync_exif",
            after: "enable_extract_summary",
            reason: "Sync EXIF must run first so exports have the original camera/lens/exposure data that Extract Summary reads."
        },
        {
            before: "enable_gps_gap_fill",
            after: "enable_extract_summary",
            reason: "Extract Summary uses GPS for reverse geocoding. Without GPS Gap Fill, photos missing coordinates will have no location in their summary."
        },
        {
            before: "enable_gps_set_loc",
            after: "enable_gps_gap_fill",
            reason: "Set GPS Location writes coordinates from a named location. GPS Gap Fill can then use those as donor photos for remaining gaps."
        },
        {
            before: "enable_gps_set_loc",
            after: "enable_extract_summary",
            reason: "Set GPS Location provides coordinates that Extract Summary uses for reverse geocoding."
        },
        {
            before: "enable_gps_set_loc",
            after: "enable_geo_rename",
            reason: "Set GPS Location provides coordinates that Geo Rename uses for location-based filenames."
        },
        {
            before: "enable_gps_gap_fill",
            after: "enable_annotate_desc",
            reason: "Descriptions reference location context. GPS must be filled first so the LLM prompt includes accurate location data."
        },
        {
            before: "enable_gps_gap_fill",
            after: "enable_annotate_kw",
            reason: "Keywords include location-based tags. GPS must be filled first so location keywords are accurate."
        },
        {
            before: "enable_gps_gap_fill",
            after: "enable_geo_rename",
            reason: "Geo Rename builds filenames from GPS coordinates. Without GPS Gap Fill, photos missing coordinates will not get location-based names."
        },
        {
            before: "enable_gps_gap_fill",
            after: "enable_gopro",
            reason: "GoPro Geo Rename builds clip names from GPS coordinates. GPS must be filled first."
        },
        {
            before: "enable_extract_summary",
            after: "enable_annotate_desc",
            reason: "Extract Summary writes technical metadata (camera, exposure, location) to comment fields. The description prompt reads these fields for context."
        },
        {
            before: "enable_extract_summary",
            after: "enable_annotate_kw",
            reason: "Extract Summary writes technical metadata that the keyword prompt uses for context (location name, camera model, etc.)."
        },
        {
            before: "enable_annotate_desc",
            after: "enable_annotate_kw",
            reason: "The keyword prompt reads the generated description to produce more relevant keywords. Descriptions must be written first."
        },
        {
            before: "enable_gps_gap_fill",
            after: "enable_annotate_hl",
            reason: "Headlines reference location context. GPS must be filled first so the LLM prompt includes accurate location data."
        },
        {
            before: "enable_extract_summary",
            after: "enable_annotate_hl",
            reason: "Extract Summary writes technical metadata that the headline prompt uses for context."
        },
        {
            before: "enable_annotate_desc",
            after: "enable_annotate_hl",
            reason: "Headlines work best after descriptions are written, giving the LLM more context about the scene."
        },
        {
            before: "enable_extract_summary",
            after: "enable_geo_rename",
            reason: "Extract Summary should run before renaming so the summary is written while files still have their original names."
        },
        {
            before: "enable_annotate_desc",
            after: "enable_geo_rename",
            reason: "Annotations should complete before geo-renaming files, so metadata is fully written under the original filenames."
        },
        {
            before: "enable_annotate_kw",
            after: "enable_geo_rename",
            reason: "Keywords should be written before geo-renaming files."
        },
        {
            before: "enable_annotate_desc",
            after: "enable_contact_sheet",
            reason: "Contact sheet captions use IPTC/EXIF descriptions. Annotate first so captions include the generated text."
        },
        {
            before: "enable_annotate_kw",
            after: "enable_contact_sheet",
            reason: "Generate keywords before the contact sheet so keyword metadata is available for captions."
        },
        {
            before: "enable_extract_summary",
            after: "enable_contact_sheet",
            reason: "Extract Summary should run before Contact Sheet so the summary text is available for captions."
        },
        {
            before: "enable_extract_summary",
            after: "enable_scrub",
            reason: "Scrub clears metadata fields that Extract Summary writes to. Run Extract Summary first or the summary will be erased."
        },
        {
            before: "enable_annotate_desc",
            after: "enable_scrub",
            reason: "Scrub clears metadata fields that description annotation writes to. Annotate first or the descriptions will be erased."
        },
        {
            before: "enable_annotate_kw",
            after: "enable_scrub",
            reason: "Scrub clears keyword fields. Generate keywords first or they will be erased."
        },
        {
            before: "enable_contact_sheet",
            after: "enable_scrub",
            reason: "Contact sheet reads metadata for captions. Generate the contact sheet before scrubbing fields."
        },
        {
            before: "enable_geo_rename",
            after: "enable_scrub",
            reason: "Geo Rename should complete before scrubbing, as scrubbing may remove metadata that rename needs."
        }
    ];

    // Track selection order (keys in the order the user checked them)
    var selectionOrder = [];
    var orderWarningEl = document.getElementById("order-warning");

    // All step badges indexed by key
    var stepBadges = {};
    document.querySelectorAll(".step-badge[data-step-key]").forEach(function(el) {
        stepBadges[el.getAttribute("data-step-key")] = el;
    });

    function updateStepSequencing() {
        // Build the current selection order from selectionOrder
        // (only keep keys that are still checked)
        var activeOrder = [];
        for (var i = 0; i < selectionOrder.length; i++) {
            var key = selectionOrder[i];
            var cb = document.querySelector('input[name="' + key + '"]');
            if (cb && cb.checked) {
                activeOrder.push(key);
            }
        }
        selectionOrder = activeOrder;
        psEmit("ps:steps", {count: selectionOrder.length});

        // Update all badges: show sequence number or reset
        for (var key in stepBadges) {
            var badge = stepBadges[key];
            var idx = activeOrder.indexOf(key);
            if (idx >= 0) {
                badge.textContent = "Step " + (idx + 1);
                badge.style.display = "";
                badge.classList.remove("step-warn");
            } else {
                badge.textContent = "";
                badge.style.display = "none";
                badge.classList.remove("step-warn");
            }
        }

        // Check ordering violations
        var issues = [];
        for (var r = 0; r < ORDER_RULES.length; r++) {
            var rule = ORDER_RULES[r];
            var posB = activeOrder.indexOf(rule.before);
            var posA = activeOrder.indexOf(rule.after);
            // Only flag if both are selected and order is wrong
            if (posB >= 0 && posA >= 0 && posB > posA) {
                issues.push({
                    before: rule.before,
                    after: rule.after,
                    reason: rule.reason,
                    posB: posB,
                    posA: posA
                });
                // Mark both badges
                stepBadges[rule.before].classList.add("step-warn");
                stepBadges[rule.after].classList.add("step-warn");
            }
        }

        // Compute suggested order for reuse
        var suggested = activeOrder.slice().sort(function(a, b) {
            return (STEP_RECOMMENDED_ORDER[a] || 99) - (STEP_RECOMMENDED_ORDER[b] || 99);
        });

        // Render the order warning
        if (issues.length === 0) {
            orderWarningEl.style.display = "none";
            orderWarningEl.classList.remove("expanded");
            orderOverride = false;
            return;
        }

        // Reset override when issues change
        orderOverride = false;

        var html = '<div class="ow-header" onclick="this.parentElement.classList.toggle(\'expanded\')">';
        html += '<i class="bi bi-shuffle"></i> ';
        html += issues.length + ' step ordering ' + (issues.length === 1 ? 'concern' : 'concerns');
        html += ' <i class="bi bi-chevron-down" style="font-size:.65rem;margin-left:.3rem"></i>';
        html += '</div>';
        html += '<div class="ow-detail">';

        for (var j = 0; j < issues.length; j++) {
            var iss = issues[j];
            html += '<div class="ow-issue">';
            html += '<i class="bi bi-shuffle" style="font-size:.7rem"></i> ';
            html += '<strong>' + STEP_LABELS[iss.before] + '</strong>';
            html += ' (step ' + (iss.posB + 1) + ')';
            html += ' is typically run before ';
            html += '<strong>' + STEP_LABELS[iss.after] + '</strong>';
            html += ' (step ' + (iss.posA + 1) + ')';
            html += '</div>';
            html += '<div class="ow-issue" style="padding-left:1.1rem;color:#999;font-size:.75rem">';
            html += iss.reason;
            html += '</div>';
        }

        // Suggested order
        html += '<div class="ow-suggestion">';
        html += '<i class="bi bi-lightbulb" style="font-size:.7rem"></i> Suggested order: ';
        for (var k = 0; k < suggested.length; k++) {
            if (k > 0) html += ' &rarr; ';
            html += STEP_LABELS[suggested[k]];
        }
        html += '</div>';

        // Action buttons
        html += '<div class="ow-actions">';
        html += '<button type="button" class="btn btn-sm ow-btn-reorder" id="btn-use-suggested">';
        html += '<i class="bi bi-arrow-repeat"></i> Use suggested order</button>';
        html += '<button type="button" class="btn btn-sm ow-btn-override" id="btn-override-order">';
        html += '<i class="bi bi-unlock"></i> Keep my order</button>';
        html += '</div>';

        html += '</div>';

        orderWarningEl.innerHTML = html;
        orderWarningEl.style.display = "block";

        // Wire up the "Use suggested order" button
        document.getElementById("btn-use-suggested").addEventListener("click", function() {
            selectionOrder = suggested.slice();
            updateStepSequencing();
        });

        // Wire up the "Keep my order" override button
        document.getElementById("btn-override-order").addEventListener("click", function() {
            orderOverride = true;
            orderWarningEl.classList.add("ow-overridden");
            var overMsg = orderWarningEl.querySelector(".ow-override-msg");
            if (!overMsg) {
                var div = document.createElement("div");
                div.className = "ow-override-msg";
                div.innerHTML = '<i class="bi bi-exclamation-triangle"></i> '
                    + 'Order override active. The selected step sequence may produce '
                    + 'unexpected results if dependencies are not met.';
                orderWarningEl.querySelector(".ow-detail").appendChild(div);
            }
            // Hide action buttons after override
            var actions = orderWarningEl.querySelector(".ow-actions");
            if (actions) actions.style.display = "none";
        });
    }

    // Returns an object with validation results for pre-run check
    function validateWorkflow() {
        var result = { valid: true, errors: [], warnings: [] };
        var data = collectFormData();

        // Check which steps are enabled
        var enabledSteps = selectionOrder.filter(function(key) { return data[key]; });
        var onlyPhotofolders = enabledSteps.length === 1 && enabledSteps[0] === "enable_photofolders";
        var hasPhotofolders = enabledSteps.indexOf("enable_photofolders") >= 0;

        // 1) Folder check — skip if ONLY photofolders is enabled (it creates folders, doesn't need one)
        if (!onlyPhotofolders) {
            if (!data.photo_dir) {
                result.valid = false;
                result.errors.push("No photo directory specified.");
            } else if (!folderValid) {
                result.valid = false;
                result.errors.push("Photo directory has not been validated. Click the check button or type a valid path.");
            }
        }

        // Photofolders-specific validation
        if (hasPhotofolders && !data.pf_project_name) {
            result.valid = false;
            result.errors.push("Create Project Folders: project name is required.");
        }

        // 2) At least one step
        var activeSteps = selectionOrder.filter(function(key) {
            return data[key];
        });
        if (activeSteps.length === 0) {
            result.valid = false;
            result.errors.push("No workflow steps are enabled.");
            return result;
        }

        // 3) Ordering issues
        var issues = [];
        for (var r = 0; r < ORDER_RULES.length; r++) {
            var rule = ORDER_RULES[r];
            var posB = activeSteps.indexOf(rule.before);
            var posA = activeSteps.indexOf(rule.after);
            if (posB >= 0 && posA >= 0 && posB > posA) {
                issues.push(rule);
            }
        }

        if (issues.length > 0 && !orderOverride) {
            result.valid = false;
            result.errors.push(
                issues.length + " step ordering " + (issues.length === 1 ? "concern" : "concerns")
                + " detected. Use the suggested order or click \"Keep my order\" to override."
            );
        } else if (issues.length > 0 && orderOverride) {
            result.warnings.push(
                "Running with " + issues.length + " order " + (issues.length === 1 ? "override" : "overrides")
                + ". Results may differ from expected behavior."
            );
        }

        // 5) Logical warnings (non-blocking)
        if (data.enable_scrub && (data.enable_annotate_desc || data.enable_annotate_kw || data.enable_extract_summary)) {
            var scrubPos = activeSteps.indexOf("enable_scrub");
            var writeSteps = ["enable_annotate_desc", "enable_annotate_kw", "enable_extract_summary"];
            var anyWriteAfter = writeSteps.some(function(ws) {
                var p = activeSteps.indexOf(ws);
                return p >= 0 && p > scrubPos;
            });
            if (anyWriteAfter) {
                result.warnings.push("Scrub Metadata is scheduled before a step that writes metadata. The scrubbed fields will be overwritten.");
            }
        }

        if (data.enable_geo_rename && data.enable_extract_summary) {
            var renPos = activeSteps.indexOf("enable_geo_rename");
            var sumPos = activeSteps.indexOf("enable_extract_summary");
            if (renPos >= 0 && sumPos >= 0 && renPos < sumPos) {
                result.warnings.push("Geo Rename will change filenames before Extract Summary runs. Summary log output will reference the new filenames.");
            }
        }

        return result;
    }

    // ---- Sidebar step clicking: show config in inspector ----

    var activeStepKey = "";  // track which step is currently shown

    function closeInspector() {
        // Return any currently-displayed config panel to its hidden state
        var currentConfig = inspectorContent.querySelector(".step-config");
        if (currentConfig) {
            currentConfig.style.display = "none";
            form.appendChild(currentConfig);
        }
        document.querySelectorAll(".sidebar-step").forEach(function(s) {
            s.classList.remove("active");
        });
        inspectorTitle.textContent = "";
        activeStepKey = "";
        psEmit("ps:step", {key: ""});
    }

    document.querySelectorAll(".sidebar-step").forEach(function(el) {
        el.addEventListener("click", function(e) {
            // Don't navigate inspector when clicking checkbox, tooltip, or docs link
            if (e.target.classList.contains("form-check-input") ||
                e.target.classList.contains("step-tooltip") ||
                e.target.classList.contains("step-docs-link")) {
                return;
            }
            var stepKey = el.dataset.step;
            var enableKey = SIDEBAR_STEP_MAP[stepKey];

            // Toggle: clicking the same step again closes the inspector
            if (activeStepKey === stepKey) {
                closeInspector();
                return;
            }

            // Close any open panel first
            closeInspector();

            el.classList.add("active");
            activeStepKey = stepKey;
            psEmit("ps:step", {key: stepKey});

            // Show the selected config in the inspector
            var configId = STEP_CONFIG_MAP[enableKey];
            var config = configId ? document.getElementById(configId) : null;
            if (config) {
                inspectorContent.appendChild(config);
                config.style.display = "block";
                inspectorTitle.textContent = STEP_LABELS[enableKey] || stepKey;
            } else {
                inspectorTitle.textContent = STEP_LABELS[enableKey] || stepKey;
            }
        });
    });

    // Close inspector when clicking outside sidebar steps and inspector
    document.querySelector(".app-main").addEventListener("click", function(e) {
        if (!activeStepKey) return;
        // Don't close if clicking inside the inspector panel itself
        if (inspectorPanel.contains(e.target)) return;
        closeInspector();
    });

    // ---- Toggle step enable/disable based on checkboxes ----

    // Photofolders is mutually exclusive with all other steps
    function _syncPhotofoldersExclusion() {
        var pfCb = document.querySelector('input[name="enable_photofolders"]');
        if (!pfCb) return;
        var pfChecked = pfCb.checked;

        document.querySelectorAll(".section-toggle").forEach(function(other) {
            if (other.name === "enable_photofolders") return;
            var step = other.closest(".sidebar-step");
            if (pfChecked) {
                other.disabled = true;
                if (other.checked) {
                    other.checked = false;
                    var idx = selectionOrder.indexOf(other.name);
                    if (idx >= 0) selectionOrder.splice(idx, 1);
                }
                if (step) step.style.opacity = "0.35";
            } else {
                other.disabled = false;
                if (step) step.style.opacity = "";
            }
        });
    }

    document.querySelectorAll(".section-toggle").forEach(function(cb) {
        function syncState() {
            if (cb.checked) {
                // Track selection order: append if not already present
                if (selectionOrder.indexOf(cb.name) === -1) {
                    selectionOrder.push(cb.name);
                }
            } else {
                // Remove from selection order
                var idx = selectionOrder.indexOf(cb.name);
                if (idx >= 0) selectionOrder.splice(idx, 1);
            }
            _syncPhotofoldersExclusion();
            updateStepSequencing();
        }

        cb.addEventListener("change", function(e) {
            e.stopPropagation(); // Don't trigger sidebar-step click
            syncState();
        });
        syncState();
    });

    // ---- Environment variable checks (disable steps missing required keys) ----

    var GEOCODIO_STEPS = [
        "enable_gps_set_loc", "enable_extract_summary",
        "enable_geo_rename", "enable_gopro"
    ];

    fetch("/api/env_check")
        .then(function(res) { return res.json(); })
        .then(function(env) {
            if (!env.geocodio_api_key) {
                GEOCODIO_STEPS.forEach(function(stepKey) {
                    var cb = document.querySelector('input[name="' + stepKey + '"]');
                    if (!cb) return;
                    cb.disabled = true;
                    cb.title = "Requires GEOCODIO_API_KEY environment variable";
                    var step = cb.closest(".sidebar-step");
                    if (step) {
                        step.style.opacity = "0.35";
                        step.title = "Requires GEOCODIO_API_KEY environment variable";
                    }
                });
            }
        })
        .catch(function() {});

    // ---- Header meta update ----

    function updateHeaderMeta(stats) {
        var meta = document.getElementById("header-meta");
        if (!meta) return;
        if (!stats) { meta.innerHTML = ''; return; }
        meta.innerHTML = '';
        // Photo count (the folder itself is on the header's folder button)
        if (stats.total !== undefined) {
            var countEl = document.createElement('span');
            countEl.className = 'header-meta-item';
            countEl.textContent = stats.total + ' photos';
            meta.appendChild(countEl);
        }
        // GPS %
        if (stats.pct_gps !== undefined) {
            var gpsEl = document.createElement('span');
            gpsEl.className = 'header-meta-item';
            gpsEl.textContent = stats.pct_gps + '% GPS';
            meta.appendChild(gpsEl);
        }
        // Date range
        if (stats.date_min && stats.date_max) {
            var dateEl = document.createElement('span');
            dateEl.className = 'header-meta-item';
            dateEl.textContent = formatExifDateRange(stats.date_min, stats.date_max);
            meta.appendChild(dateEl);
        }
    }

    // ---- Pipeline strip ----

    // warningSteps: indexes of steps that finished with per-file failures
    // (script exit code 3); shown in the warning colour instead of green.
    // progress: {step, i, n, file} from the running script's @@progress lines
    function updatePipelineStrip(steps, currentStep, status, warningSteps, progress) {
        warningSteps = warningSteps || [];
        var strip = document.getElementById("pipeline-strip");
        if (!strip) return;
        strip.style.display = "flex";
        strip.innerHTML = '';
        for (var i = 0; i < steps.length; i++) {
            if (i > 0) {
                var conn = document.createElement('div');
                conn.className = 'pipeline-connector';
                strip.appendChild(conn);
            }
            var node = document.createElement('div');
            node.className = 'pipeline-node';
            if ((status === 'done' || i < currentStep) && warningSteps.indexOf(i) >= 0) {
                node.classList.add('warning');
                node.title = 'Finished, but some files failed (see log)';
                node.innerHTML = '<i class="bi bi-exclamation-triangle-fill"></i> ' + escapeHtml(steps[i]);
            } else if (status === 'done' || i < currentStep) {
                node.classList.add('done');
                node.innerHTML = '<i class="bi bi-check-circle-fill"></i> ' + escapeHtml(steps[i]);
            } else if (i === currentStep && status === 'running') {
                node.classList.add('running');
                var counter = (progress && progress.step === i && progress.n > 0)
                    ? ' \u00b7 ' + progress.i + '/' + progress.n : '';
                node.innerHTML = '<i class="bi bi-arrow-repeat"></i> ' + escapeHtml(steps[i] + counter);
                if (progress && progress.step === i && progress.file) node.title = progress.file;
            } else if ((status === 'failed' || status === 'cancelled') && i === currentStep) {
                node.classList.add('failed');
                node.innerHTML = '<i class="bi bi-x-circle-fill"></i> ' + escapeHtml(steps[i]);
            } else {
                node.innerHTML = '&#9675; ' + escapeHtml(steps[i]);
            }
            strip.appendChild(node);
        }
    }

    // ---- Folder Validation ----

    function setFolderStatus(html, cls) {
        folderStatus.innerHTML = html;
        folderStatus.className = "mt-1 " + (cls || "");
    }

    var lastResolvedPath = "";

    function validateFolder(path) {
        if (!path) {
            lastResolvedPath = "";
            setFolderStatus("");
            hideFolderMetaStats();
            hidePhotoThumbs();
            hideContentViewTabs();
            hideBackupRow();
            photoDirInput.classList.remove("is-valid", "is-invalid");
            folderValid = false;
            updateHeaderMeta(null);
            return;
        }

        setFolderStatus('<i class="bi bi-hourglass-split"></i> Checking...', "text-secondary");

        fetch("/api/validate_folder?path=" + encodeURIComponent(path))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (!data.valid) {
                    lastResolvedPath = "";
                    setFolderStatus(
                        '<i class="bi bi-x-circle-fill"></i> ' + data.reason,
                        "text-danger"
                    );
                    photoDirInput.classList.remove("is-valid");
                    photoDirInput.classList.add("is-invalid");
                    folderValid = false;
                    psEmit("ps:folder", {path: "", error: data.reason});
                    updateHeaderMeta(null);
                    hidePhotoThumbs();
                    hideContentViewTabs();
            hideBackupRow();
                } else {
                    var resolvedPath = data.path;
                    var isNewPath = resolvedPath !== lastResolvedPath;
                    lastResolvedPath = resolvedPath;

                    if (data.warning) {
                        setFolderStatus(
                            '<i class="bi bi-exclamation-triangle-fill"></i> ' + data.warning +
                            ' <span class="text-muted">(resolved: ' + resolvedPath + ')</span>',
                            "text-warning"
                        );
                    } else {
                        setFolderStatus(
                            '<i class="bi bi-check-circle-fill"></i> ' +
                            data.photo_count + ' photo file' + (data.photo_count !== 1 ? 's' : '') +
                            ' found <span class="text-muted">(resolved: ' + resolvedPath + ')</span>',
                            "text-success"
                        );
                    }
                    photoDirInput.classList.remove("is-invalid");
                    photoDirInput.classList.add("is-valid");
                    folderValid = true;
                    psEmit("ps:folder", {path: resolvedPath, photoCount: data.photo_count || 0,
                                         subfolders: (data.subfolders || []).length,
                                         total: (data.photo_count || 0) || (data.subfolders || []).reduce(
                                             function(n, f) { return n + (f.photo_count || 0); }, 0)});
                    autoDefaultMaxPerSheet(data.photo_count);
                    showContentViewTabs();
                    showBackupRow();

                    // Store detected subfolders and photo count for project mode
                    detectedSubfolders = data.subfolders || [];
                    detectedPhotoCount = data.photo_count || 0;
                    if (detectedSubfolders.length > 0 && data.photo_count === 0) {
                        var totalSub = detectedSubfolders.reduce(function(s, f) { return s + f.photo_count; }, 0);
                        setFolderStatus(
                            '<i class="bi bi-folder2-open"></i> Project folder: ' +
                            detectedSubfolders.length + ' subfolder' + (detectedSubfolders.length !== 1 ? 's' : '') +
                            ' with ' + totalSub + ' total photos' +
                            ' <span class="text-muted">(resolved: ' + resolvedPath + ')</span>',
                            "text-success"
                        );
                    }

                    // Only reload data if the resolved path actually changed
                    if (isNewPath) {
                        fetchFolderMetaStats(resolvedPath);
                        fetchPhotoThumbs(resolvedPath, 1);
                        resetMapState();
                        checkBlurResultsAvailable(resolvedPath);
                        refreshRuns();
                    }
                }
            })
            .catch(function() {
                lastResolvedPath = "";
                setFolderStatus(
                    '<i class="bi bi-x-circle-fill"></i> Validation request failed',
                    "text-danger"
                );
                folderValid = false;
                updateHeaderMeta(null);
                hidePhotoThumbs();
                hideContentViewTabs();
            hideBackupRow();
            });
    }

    function autoDefaultMaxPerSheet(photoCount) {
        var input = document.getElementById("cs-max-per-sheet");
        if (!input) return;
        // Only auto-set if the user hasn't manually changed it from the default
        var current = parseInt(input.value, 10);
        if (current === 0 && photoCount > 60) {
            input.value = "60";
        }
    }

    function hideFolderMetaStats() {
        folderMetaStats.style.display = "none";
        folderMetaStats.innerHTML = "";
    }

    function fetchFolderMetaStats(resolvedPath) {
        lastMetaPath = resolvedPath;
        folderMetaStats.innerHTML = '<span class="text-muted"><i class="bi bi-hourglass-split"></i> Scanning metadata...</span>';
        folderMetaStats.style.display = "block";

        fetch("/api/folder_meta?path=" + encodeURIComponent(resolvedPath))
            .then(function(res) {
                return res.json().then(function(data) {
                    return {ok: res.ok, data: data};
                });
            })
            .then(function(result) {
                if (!result.ok || result.data.error) {
                    var msg = (result.data && result.data.error) || "HTTP error";
                    folderMetaStats.innerHTML = '';
                    var span = document.createElement('span');
                    span.className = 'text-muted';
                    var warnIcon = document.createElement('i');
                    warnIcon.className = 'bi bi-exclamation-triangle';
                    span.appendChild(warnIcon);
                    span.appendChild(document.createTextNode(' ' + msg));
                    folderMetaStats.appendChild(span);
                    return;
                }
                renderFolderMetaStats(result.data);
                // Update header meta with stats
                updateHeaderMeta(result.data);
            })
            .catch(function(err) {
                folderMetaStats.innerHTML = '';
                var span = document.createElement('span');
                span.className = 'text-muted';
                var warnIcon = document.createElement('i');
                warnIcon.className = 'bi bi-exclamation-triangle';
                span.appendChild(warnIcon);
                span.appendChild(document.createTextNode(' Metadata scan unavailable: ' + (err.message || err)));
                folderMetaStats.appendChild(span);
            });
    }

    var lastMetaPath = "";  // track resolved path for "scan all" button

    function renderFolderMetaStats(d) {
        var isSampled = d.sampled < d.total;
        var sampleNote = isSampled
            ? " (sampled " + d.sampled + " of " + d.total + ")"
            : " (" + d.total + " files)";

        folderMetaStats.innerHTML = "";
        folderMetaStats.style.display = "block";

        var label = document.createElement("span");
        label.className = "fms-label";
        label.textContent = "Metadata coverage" + sampleNote + ":";
        folderMetaStats.appendChild(label);

        var statsHtml =
            renderMetaStat("bi-geo-alt-fill", "GPS", d.has_gps, d.sampled, d.pct_gps) +
            renderMetaStat("bi-card-text", "IPTC Caption", d.has_caption, d.sampled, d.pct_caption) +
            renderMetaStat("bi-chat-square-text", "UserComment", d.has_comment, d.sampled, d.pct_comment) +
            renderMetaStat("bi-tags-fill", "Keywords", d.has_keywords || 0, d.sampled, d.pct_keywords || 0);

        // Date range
        if (d.date_min && d.date_max) {
            var dateStr = formatExifDateRange(d.date_min, d.date_max);
            statsHtml += '<span class="fms-stat" style="color:var(--ps-text)">'
                + '<i class="bi bi-calendar-range"></i> ' + dateStr + '</span>';
        }

        // Camera breakdown
        if (d.cameras && Object.keys(d.cameras).length > 0) {
            var cameraStr = formatCameraBreakdown(d.cameras);
            statsHtml += '<span class="fms-stat" style="color:var(--ps-text)" title="'
                + formatCameraFull(d.cameras) + '">'
                + '<i class="bi bi-camera"></i> ' + cameraStr + '</span>';
        }

        folderMetaStats.insertAdjacentHTML("beforeend", statsHtml);

        // Show "Scan all" button if this was a sample
        if (isSampled && lastMetaPath) {
            var scanBtn = document.createElement("button");
            scanBtn.type = "button";
            scanBtn.className = "btn btn-sm btn-photoshell";
            scanBtn.style.marginLeft = "auto";
            scanBtn.style.fontSize = "11px";
            scanBtn.style.padding = "2px 8px";
            scanBtn.innerHTML = '<i class="bi bi-arrow-repeat"></i> Scan all ' + d.total;
            scanBtn.addEventListener("click", function() {
                scanBtn.disabled = true;
                scanBtn.innerHTML = '<i class="bi bi-hourglass-split"></i> Scanning...';
                fetch("/api/folder_meta?path=" + encodeURIComponent(lastMetaPath) + "&limit=0")
                    .then(function(res) { return res.json(); })
                    .then(function(data) {
                        if (data.error) {
                            scanBtn.textContent = "Error: " + data.error;
                            return;
                        }
                        renderFolderMetaStats(data);
                        updateHeaderMeta(data);
                    })
                    .catch(function() {
                        scanBtn.textContent = "Scan failed";
                    });
            });
            folderMetaStats.appendChild(scanBtn);
        }
    }

    function formatExifDate(dto) {
        // EXIF format: "YYYY:MM:DD HH:MM:SS" → "Mon DD, YYYY"
        if (!dto) return "";
        var parts = dto.split(" ")[0].split(":");
        if (parts.length < 3) return dto;
        var months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
        var m = parseInt(parts[1], 10) - 1;
        var d = parseInt(parts[2], 10);
        return months[m] + " " + d + ", " + parts[0];
    }

    function formatExifDateRange(dmin, dmax) {
        var minDate = dmin.split(" ")[0];
        var maxDate = dmax.split(" ")[0];
        if (minDate === maxDate) return formatExifDate(dmin);
        // Same year? Shorten
        var minParts = minDate.split(":");
        var maxParts = maxDate.split(":");
        var months = ["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
        var mMin = parseInt(minParts[1], 10) - 1;
        var dMin = parseInt(minParts[2], 10);
        var mMax = parseInt(maxParts[1], 10) - 1;
        var dMax = parseInt(maxParts[2], 10);
        if (minParts[0] === maxParts[0]) {
            return months[mMin] + " " + dMin + " \u2013 " + months[mMax] + " " + dMax + ", " + minParts[0];
        }
        return formatExifDate(dmin) + " \u2013 " + formatExifDate(dmax);
    }

    function formatCameraBreakdown(cameras) {
        var sorted = Object.keys(cameras).sort(function(a, b) { return cameras[b] - cameras[a]; });
        var parts = [];
        var shown = Math.min(sorted.length, 2);
        for (var i = 0; i < shown; i++) {
            parts.push(sorted[i] + " (" + cameras[sorted[i]] + ")");
        }
        if (sorted.length > shown) {
            parts.push("+" + (sorted.length - shown) + " more");
        }
        return parts.join(", ");
    }

    function formatCameraFull(cameras) {
        var sorted = Object.keys(cameras).sort(function(a, b) { return cameras[b] - cameras[a]; });
        return sorted.map(function(m) { return m + ": " + cameras[m]; }).join(", ");
    }

    function renderMetaStat(icon, label, count, total, pct) {
        var cls = "fms-none";
        if (pct >= 80) cls = "fms-good";
        else if (pct > 0) cls = "fms-partial";
        return '<span class="fms-stat ' + cls + '">'
            + '<i class="bi ' + icon + '"></i> '
            + label + ': ' + count + '/' + total
            + ' <small>(' + pct + '%)</small>'
            + '</span>';
    }

    // ---- Workflow Presets ----

    var presetSelect = document.getElementById("preset-select");
    var presetControls = document.getElementById("preset-controls");
    var btnPresetSave = document.getElementById("btn-preset-save");
    var btnPresetDelete = document.getElementById("btn-preset-delete");

    function fetchPresets() {
        fetch("/api/presets")
            .then(function(res) { return res.json(); })
            .then(function(data) {
                presetSelect.innerHTML = '<option value="">— No preset —</option>';
                (data.presets || []).forEach(function(name) {
                    var opt = document.createElement("option");
                    opt.value = name;
                    opt.textContent = name;
                    presetSelect.appendChild(opt);
                });
                presetControls.style.display = "";
            })
            .catch(function() { /* presets unavailable */ });
    }

    presetSelect.addEventListener("change", function() {
        var name = presetSelect.value;
        if (!name) return;
        fetch("/api/presets/" + encodeURIComponent(name))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) return;
                applyPreset(data.config || {});
            });
    });

    function applyPreset(config) {
        // Fill form fields from preset config
        Object.keys(config).forEach(function(key) {
            var el = document.querySelector('[name="' + key + '"]');
            if (!el) return;
            if (el.type === "checkbox") {
                el.checked = !!config[key];
            } else {
                el.value = config[key] || "";
            }
        });
    }

    btnPresetSave.addEventListener("click", function() {
        var name = prompt("Preset name (letters, numbers, hyphens, underscores):");
        if (!name) return;
        name = name.trim().replace(/\s+/g, "-");
        if (!/^[a-zA-Z0-9_-]+$/.test(name)) {
            alert("Invalid name. Use only letters, numbers, hyphens, underscores.");
            return;
        }
        var config = collectFormData();
        delete config.photo_dir;
        delete config.step_order;

        fetch("/api/presets", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({name: name, config: config})
        })
        .then(function(res) { return res.json(); })
        .then(function(data) {
            if (data.ok) {
                fetchPresets();
                presetSelect.value = name;
            } else {
                alert(data.error || "Failed to save preset");
            }
        });
    });

    btnPresetDelete.addEventListener("click", function() {
        var name = presetSelect.value;
        if (!name) return;
        if (!confirm("Delete preset \"" + name + "\"?")) return;
        fetch("/api/presets/" + encodeURIComponent(name), {method: "DELETE"})
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.ok) fetchPresets();
            });
    });

    // Load presets on page load
    fetchPresets();

    // ---- Toasts (DESIGN.md: bottom-right, max 3, auto-dismiss) ----

    function showToast(message, kind, action) {
        var stack = document.getElementById("ps-toast-stack");
        if (!stack) {
            stack = document.createElement("div");
            stack.id = "ps-toast-stack";
            stack.className = "ps-toast-stack";
            stack.setAttribute("role", "status");
            stack.setAttribute("aria-live", "polite");
            document.body.appendChild(stack);
        }
        var toast = document.createElement("div");
        toast.className = "ps-toast ps-toast-" + (kind || "info");
        var text = document.createElement("span");
        text.textContent = message;
        toast.appendChild(text);
        if (action) {
            var btn = document.createElement("button");
            btn.type = "button";
            btn.className = "ps-toast-action";
            btn.textContent = action.label;
            btn.addEventListener("click", function() {
                action.onClick();
                toast.remove();
            });
            toast.appendChild(btn);
        }
        stack.appendChild(toast);
        while (stack.children.length > 3) stack.removeChild(stack.firstChild);
        setTimeout(function() { toast.remove(); }, action ? 8000 : 4000);
    }

    function postJson(url, body) {
        return fetch(url, {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(body),
        }).then(function(res) {
            return res.json().then(function(data) { return {status: res.status, body: data}; },
                                   function() { return {status: res.status, body: {}}; });
        });
    }

    // ---- Runs panel: this folder's run history, changes and undo (/api/runs) ----

    var runsPanel = document.getElementById("runs-panel");
    var runsToggle = document.getElementById("runs-panel-toggle");
    var runsBody = document.getElementById("runs-panel-body");
    var runsList = document.getElementById("runs-list");
    var runsEmpty = document.getElementById("runs-empty");
    var runsCount = document.getElementById("runs-count");
    var runsTimer = null;
    var lastRunsJson = "";
    var openRunDetails = {};      // run id -> "log" | "changes"
    var highlightJobId = null;

    function setRunsOpen(open) {
        runsBody.hidden = !open;
        runsToggle.setAttribute("aria-expanded", open ? "true" : "false");
        runsPanel.classList.toggle("open", open);
        if (open && !runsTimer) runsTimer = setInterval(refreshRuns, 5000);
        if (!open && runsTimer) { clearInterval(runsTimer); runsTimer = null; }
        if (open) refreshRuns();
    }
    runsToggle.addEventListener("click", function() { setRunsOpen(runsBody.hidden); });

    function runStatus(run) {
        if (run.undone_by) return ["Undone", "undone"];
        if (run.redone_by) return ["Redone", "undone"];
        if (run.status === "running") return ["Running", "running"];
        if (run.status === "done") return run.warnings ? ["Done with warnings", "warn"] : ["Done", "done"];
        if (run.status === "failed") return ["Failed", "failed"];
        if (run.status === "interrupted") return ["Interrupted", "muted"];
        if (run.status === "cancelled") return ["Cancelled", "muted"];
        return [run.status || "?", "muted"];
    }

    function relativeTime(epochSeconds) {
        if (!epochSeconds) return "";
        var secs = Math.max(0, Date.now() / 1000 - epochSeconds);
        if (secs < 60) return "just now";
        if (secs < 3600) return Math.round(secs / 60) + " min ago";
        if (secs < 86400) return Math.round(secs / 3600) + " h ago";
        if (secs < 7 * 86400) return Math.round(secs / 86400) + " days ago";
        return new Date(epochSeconds * 1000).toLocaleDateString();
    }

    function runSummary(run) {
        var c = run.counts || {};
        var parts = [(c.changed || 0) + " changed"];
        if (c.renamed) parts.push(c.renamed + " renamed");
        if (c.skipped) parts.push(c.skipped + " skipped");
        if (run.recovering) parts.push("working out what changed\u2026");
        return parts.join(" \u00b7 ");
    }

    function runCanUndo(run) {
        if (run.status === "running" || run.live_job_id || run.undone_by || run.recovering) return false;
        var c = run.counts || {};
        return run.kind === "project" ? !!(c.changed || c.renamed) : !!run.has_changes;
    }

    function baseName(path) {
        var parts = String(path || "").split("/");
        return parts[parts.length - 1];
    }

    function refreshRuns() {
        var folder = lastResolvedPath;
        if (!folder) { renderRuns([]); return; }
        fetch("/api/runs?dir=" + encodeURIComponent(folder))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (folder !== lastResolvedPath) return;
                var list = data.runs || [];
                var json = JSON.stringify(list);
                if (json !== lastRunsJson) {
                    lastRunsJson = json;
                    renderRuns(list);
                }
                reattachToLiveRun(list);
            })
            .catch(function() { /* transient */ });
    }

    function renderRuns(list) {
        runsList.textContent = "";
        runsEmpty.hidden = list.length > 0;
        runsEmpty.textContent = lastResolvedPath
            ? "No runs in this folder yet. Runs that change photos can be undone here."
            : "Choose a folder to see its runs.";
        runsCount.textContent = list.length ? String(list.length) : "";
        list.forEach(function(run) { runsList.appendChild(renderRunRow(run)); });
    }

    function runButton(label, icon, onClick) {
        var btn = document.createElement("button");
        btn.type = "button";
        btn.className = "btn btn-secondary-ps run-action";
        btn.innerHTML = '<i class="bi ' + icon + '"></i> ';
        btn.appendChild(document.createTextNode(label));
        btn.addEventListener("click", onClick);
        return btn;
    }

    function renderRunRow(run) {
        var li = document.createElement("li");
        li.className = "run-row";
        li.dataset.runId = run.id;
        if (run.live_job_id) li.dataset.jobId = run.live_job_id;
        if (highlightJobId && run.live_job_id === highlightJobId) li.classList.add("run-row-highlight");

        var main = document.createElement("div");
        main.className = "run-row-main";
        var status = runStatus(run);
        var badge = document.createElement("span");
        badge.className = "run-status run-status-" + status[1];
        badge.textContent = status[0];
        main.appendChild(badge);

        var text = document.createElement("div");
        text.className = "run-row-text";
        var title = document.createElement("div");
        title.className = "run-row-title";
        var steps = (run.steps || []).join(", ");
        if (run.kind === "undo") steps = "Undo";
        if (run.kind === "project") steps = "Project: " + steps;
        title.textContent = steps;
        if (run.folder && run.folder !== lastResolvedPath) {
            var where = document.createElement("span");
            where.className = "run-row-folder";
            where.textContent = baseName(run.folder);
            title.appendChild(where);
        }
        var meta = document.createElement("div");
        meta.className = "run-row-meta";
        meta.textContent = relativeTime(run.created_at) + " \u00b7 " + runSummary(run);
        meta.title = new Date((run.created_at || 0) * 1000).toLocaleString() + " \u00b7 run " + run.id;
        text.appendChild(title);
        text.appendChild(meta);
        main.appendChild(text);

        var detail = document.createElement("div");
        detail.className = "run-row-detail";
        detail.hidden = true;

        var actions = document.createElement("div");
        actions.className = "run-row-actions";
        actions.appendChild(runButton("Log", "bi-terminal", function() { toggleRunDetail(run, detail, "log"); }));
        if (run.has_changes) {
            actions.appendChild(runButton("Changes", "bi-list-check",
                function() { toggleRunDetail(run, detail, "changes"); }));
        }
        if (runCanUndo(run)) {
            actions.appendChild(runButton("Undo", "bi-arrow-counterclockwise", function() { undoRun(run); }));
        }
        if (run.status !== "running" && !run.live_job_id) {
            actions.appendChild(runButton("Delete", "bi-trash", function() { deleteRun(run); }));
        }
        main.appendChild(actions);
        li.appendChild(main);
        li.appendChild(detail);
        if (openRunDetails[run.id]) toggleRunDetail(run, detail, openRunDetails[run.id], true);
        return li;
    }

    function toggleRunDetail(run, detail, kind, reopen) {
        if (!reopen && !detail.hidden && detail.dataset.kind === kind) {
            detail.hidden = true;
            delete openRunDetails[run.id];
            return;
        }
        openRunDetails[run.id] = kind;
        detail.dataset.kind = kind;
        detail.hidden = false;
        detail.textContent = "Loading\u2026";
        var dir = encodeURIComponent(run.folder || lastResolvedPath);
        if (kind === "log") {
            fetch("/api/runs/" + run.id + "?log=1&dir=" + dir)
                .then(function(res) { return res.json(); })
                .then(function(data) {
                    var pre = document.createElement("pre");
                    pre.className = "run-log";
                    pre.textContent = (data.log || []).join("\n") || "(no log)";
                    detail.textContent = "";
                    detail.appendChild(pre);
                });
        } else {
            detail.textContent = "";
            loadRunChanges(run, detail, 0);
        }
    }

    // Bookkeeping fields exiftool maintains itself: undo handles them, the table hides them
    var HOUSEKEEPING_TAGS = /(:EnvelopeRecordVersion|:ApplicationRecordVersion|:XMPToolkit|:ExifVersion)$/;

    function formatValue(value) {
        if (value === null || value === undefined) return "\u2014";
        if (Array.isArray(value)) return value.join(", ");
        if (typeof value === "object") return JSON.stringify(value);
        return String(value);
    }

    function loadRunChanges(run, detail, offset) {
        var dir = encodeURIComponent(run.folder || lastResolvedPath);
        fetch("/api/runs/" + run.id + "/changes?limit=200&offset=" + offset + "&dir=" + dir)
            .then(function(res) { return res.json(); })
            .then(function(data) {
                var table = detail.querySelector("table.run-changes");
                if (!table) {
                    table = document.createElement("table");
                    table.className = "run-changes";
                    var head = table.createTHead().insertRow();
                    ["Photo", "Field", "Before", "After"].forEach(function(h) {
                        var th = document.createElement("th");
                        th.textContent = h;
                        head.appendChild(th);
                    });
                    table.createTBody();
                    detail.appendChild(table);
                }
                var body = table.tBodies[0];
                function addRow(photo, field, before, after) {
                    var tr = body.insertRow();
                    [photo, field, before, after].forEach(function(v, i) {
                        var td = tr.insertCell();
                        td.textContent = v;
                        if (i >= 2 && v === "\u2014") td.className = "run-changes-empty";
                    });
                }
                (data.items || []).forEach(function(item) {
                    var name = baseName(item.path);
                    if (item.new_path) addRow(name, "File name", name, baseName(item.new_path));
                    if (item.kept) addRow(name, "Whole file", "as exported", "replaced by Sync (kept for undo)");
                    (item.lost || []).forEach(function(what) {
                        addRow(name, what.charAt(0).toUpperCase() + what.slice(1), "present",
                               "removed (undo can't bring it back)");
                    });
                    Object.keys(item.tags || {}).forEach(function(tag) {
                        if (HOUSEKEEPING_TAGS.test(tag)) return;
                        addRow(name, tag, formatValue(item.tags[tag][0]), formatValue(item.tags[tag][1]));
                    });
                });
                var more = detail.querySelector(".run-changes-more");
                if (more) more.remove();
                var shown = offset + (data.items || []).length;
                if (shown < data.total) {
                    var btn = runButton("Show more (" + (data.total - shown) + " more photos)", "bi-chevron-down",
                        function() { loadRunChanges(run, detail, shown); });
                    btn.classList.add("run-changes-more");
                    detail.appendChild(btn);
                }
            });
    }

    function undoRun(run) {
        var c = run.counts || {};
        var msg = "Undo this run?\n\n" + (run.steps || []).join(", ") + "\n" +
            (c.changed || 0) + " photo(s) changed, " + (c.renamed || 0) + " renamed.\n\n" +
            "Anything edited since the run is left as it is and listed in the log.";
        if (!confirm(msg)) return;
        postJson("/api/runs/" + run.id + "/undo", {dir: run.folder || lastResolvedPath})
            .then(function(r) {
                if (r.status === 202) {
                    attachToJob(r.body.job_id, ["Undo"], "Undoing run " + run.id + "...\n");
                    refreshRuns();
                } else if (r.body && r.body.busy) {
                    showBusyToast(r.body);
                } else {
                    showToast((r.body && r.body.error) || "Undo failed", "danger");
                }
            })
            .catch(function() { showToast("Undo request failed", "danger"); });
    }

    function deleteRun(run) {
        if (!confirm("Delete this run's record? It can't be undone after that.")) return;
        fetch("/api/runs/" + run.id + "?dir=" + encodeURIComponent(run.folder || lastResolvedPath),
              {method: "DELETE"})
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) showToast(data.error, "danger");
                delete openRunDetails[run.id];
                refreshRuns();
            });
    }

    function showBusyToast(body) {
        showToast(body.error || "A run is already working on this folder", "warning", {
            label: "Show",
            onClick: function() {
                highlightJobId = body.busy && body.busy.job_id;
                lastRunsJson = "";
                setRunsOpen(true);
                runsPanel.scrollIntoView({behavior: "smooth", block: "center"});
            },
        });
    }

    // ---- Preview: what the selected steps would change (/api/preview) ----

    var previewPanel = document.getElementById("preview-panel");
    var previewSections = document.getElementById("preview-sections");
    var previewSummary = document.getElementById("preview-summary");
    var btnPreview = document.getElementById("btn-preview");
    var btnApply = document.getElementById("btn-apply");
    var btnApplyLabel = document.getElementById("btn-apply-label");
    var btnPreviewMore = document.getElementById("btn-preview-more");
    var previewJobId = null;
    var previewRequest = null;   // the settings the preview ran with; Apply reuses them
    var previewRows = [];
    var previewShown = 0;
    var previewTicked = {};      // photo path -> included in Apply
    var previewFolderOf = {};    // photo path -> its folder (project mode)
    var previewTables = {};      // folder + "\u0000" + step -> tbody
    var PREVIEW_PAGE = 200;

    btnPreview.addEventListener("click", function() {
        if (currentJobId) {
            showToast("Wait for the current run to finish", "warning");
            return;
        }
        var data = collectFormData();
        if (detectedSubfolders.length > 0 && detectedPhotoCount === 0) {
            data.project_folders = detectedSubfolders.map(function(f) { return f.path; });
        }
        previewRequest = JSON.parse(JSON.stringify(data));
        closePreview();
        postJson("/api/preview", data)
            .then(function(r) {
                var body = r.body || {};
                if (r.status === 200) {
                    previewJobId = body.job_id;
                    psEmit("ps:job-started", {kind: "preview", jobId: body.job_id});
                    attachToJob(body.job_id, body.steps || [], "Preview (dry run): nothing is changed\n", true);
                } else if (body.busy) {
                    showBusyToast(body);
                } else {
                    showToast(body.error || "Preview failed", "danger");
                }
            })
            .catch(function() { showToast("Preview request failed", "danger"); });
    });

    document.getElementById("btn-preview-close").addEventListener("click", closePreview);

    function closePreview() {
        previewPanel.hidden = true;
        previewSections.textContent = "";
    }

    function loadPreview(jobId) {
        previewRows = [];
        previewShown = 0;
        previewTicked = {};
        previewFolderOf = {};
        var sections = [];
        function page(offset) {
            return fetch("/api/preview/" + jobId + "?limit=1000&offset=" + offset)
                .then(function(res) { return res.json(); })
                .then(function(data) {
                    if (offset === 0) sections = data.sections || [];
                    var rows = data.rows || [];
                    previewRows = previewRows.concat(rows);
                    if (rows.length && previewRows.length < data.total) return page(previewRows.length);
                });
        }
        page(0).then(function() {
            previewRows.forEach(function(row) {
                previewTicked[row.file] = true;
                previewFolderOf[row.file] = row.folder;
            });
            renderPreviewSections(sections);
            showMorePreviewRows();
            updateApplyButton();
            previewPanel.hidden = false;
            previewPanel.scrollIntoView({behavior: "smooth", block: "start"});
        }).catch(function() { showToast("Could not load the preview", "danger"); });
    }

    function previewKey(folder, step) { return folder + "\u0000" + step; }

    function renderPreviewSections(sections) {
        previewSections.textContent = "";
        previewTables = {};
        var manyFolders = sections.some(function(s) { return s.folder !== sections[0].folder; });
        sections.forEach(function(section) {
            var box = document.createElement("div");
            box.className = "preview-section";
            var head = document.createElement("h3");
            head.className = "preview-section-title";
            head.textContent = section.step;
            if (manyFolders) {
                var where = document.createElement("span");
                where.className = "run-row-folder";
                where.textContent = baseName(section.folder);
                head.appendChild(where);
            }
            box.appendChild(head);
            var note = section.error || section.note ||
                (section.rows_total ? "" : "Nothing would change.");
            if (note) {
                var p = document.createElement("p");
                p.className = "preview-section-note" + (section.error ? " preview-section-error" : "");
                p.textContent = note;
                box.appendChild(p);
            }
            if (section.rows_total) {
                var table = document.createElement("table");
                table.className = "run-changes preview-table";
                var headRow = table.createTHead().insertRow();
                var allCell = document.createElement("th");
                var all = document.createElement("input");
                all.type = "checkbox";
                all.checked = true;
                all.setAttribute("aria-label", "Include every photo in " + section.step);
                all.addEventListener("change", function() {
                    previewRows.forEach(function(row) {
                        if (row.folder === section.folder && row.step === section.step) {
                            previewTicked[row.file] = all.checked;
                        }
                    });
                    syncPreviewTicks();
                });
                allCell.appendChild(all);
                headRow.appendChild(allCell);
                ["Photo", "Field", "Now", "Would become"].forEach(function(h) {
                    var th = document.createElement("th");
                    th.textContent = h;
                    headRow.appendChild(th);
                });
                previewTables[previewKey(section.folder, section.step)] = table.createTBody();
                box.appendChild(table);
            }
            previewSections.appendChild(box);
        });
    }

    function previewFieldLabel(row) {
        if (row.tag === "*") return "All metadata";
        if (row.tag === "FileName") return "File name";
        return row.tag;
    }

    function showMorePreviewRows() {
        var end = Math.min(previewRows.length, previewShown + PREVIEW_PAGE);
        for (var i = previewShown; i < end; i++) {
            var row = previewRows[i];
            var body = previewTables[previewKey(row.folder, row.step)];
            if (!body) continue;
            var tr = body.insertRow();
            var tickCell = tr.insertCell();
            var tick = document.createElement("input");
            tick.type = "checkbox";
            tick.className = "preview-tick";
            tick.dataset.file = row.file;
            tick.checked = previewTicked[row.file] !== false;
            tick.setAttribute("aria-label", "Include " + baseName(row.file));
            tick.addEventListener("change", function(e) {
                previewTicked[e.target.dataset.file] = e.target.checked;
                syncPreviewTicks();
            });
            tickCell.appendChild(tick);
            var photo = tr.insertCell();
            photo.textContent = baseName(row.file);
            photo.title = row.file;
            tr.insertCell().textContent = previewFieldLabel(row);
            var now = tr.insertCell();
            now.textContent = formatValue(row.now);
            if (row.now === null || row.now === undefined) now.className = "run-changes-empty";
            var next = tr.insertCell();
            if (row.ai) {
                next.textContent = "written by the model";
                next.className = "preview-ai";
            } else if (row.note) {
                next.textContent = row.note;
            } else {
                next.textContent = formatValue(row.new);
                if (row.new === null) next.textContent = "(removed)";
            }
        }
        previewShown = end;
        var left = previewRows.length - previewShown;
        btnPreviewMore.hidden = left <= 0;
        btnPreviewMore.textContent = "Show more (" + left + " more changes)";
    }
    btnPreviewMore.addEventListener("click", showMorePreviewRows);

    function syncPreviewTicks() {
        previewSections.querySelectorAll(".preview-tick").forEach(function(tick) {
            tick.checked = previewTicked[tick.dataset.file] !== false;
        });
        updateApplyButton();
    }

    function tickedPhotos() {
        return Object.keys(previewTicked).filter(function(f) { return previewTicked[f]; });
    }

    function updateApplyButton() {
        var total = Object.keys(previewTicked).length;
        var n = tickedPhotos().length;
        btnApplyLabel.textContent = "Apply to " + n + " photo" + (n === 1 ? "" : "s");
        btnApply.disabled = n === 0;
        previewSummary.textContent = previewRows.length + " change" + (previewRows.length === 1 ? "" : "s") +
            " to " + total + " photo" + (total === 1 ? "" : "s");
    }

    btnApply.addEventListener("click", function() {
        var files = {};
        tickedPhotos().forEach(function(f) {
            var folder = previewFolderOf[f];
            (files[folder] = files[folder] || []).push(f);
        });
        var data = JSON.parse(JSON.stringify(previewRequest || collectFormData()));
        data.files = files;
        closePreview();
        startPipeline(data);
    });

    // Jobs this page followed to the end: never reattach to them (a cancelled
    // job keeps its run "running" until its changes are worked out)
    var finishedJobIds = {};

    // A run still working (e.g. after a page reload): follow it in the log and strip
    function reattachToLiveRun(list) {
        if (currentJobId) return;
        for (var i = 0; i < list.length; i++) {
            var run = list[i];
            if (run.live_job_id && run.live_job_status === "running" && !finishedJobIds[run.live_job_id] &&
                (!run.folder || run.folder === lastResolvedPath || run.kind === "project")) {
                setRunsOpen(true);
                attachToJob(run.live_job_id, run.kind === "undo" ? ["Undo"] : (run.steps || []),
                            "Reattached to run " + run.id + "\n");
                return;
            }
        }
    }

    // ---- Metadata Replace field discovery ----

    document.getElementById("btn-mr-discover").addEventListener("click", function() {
        var dir = lastResolvedPath || photoDirInput.value.trim();
        if (!dir) { alert("Validate a folder first."); return; }

        var status = document.getElementById("mr-discover-status");
        var cbContainer = document.getElementById("mr-field-checkboxes");
        status.innerHTML = '<i class="bi bi-hourglass-split"></i> Scanning...';

        fetch("/api/discover_text_fields?path=" + encodeURIComponent(dir))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) { status.textContent = data.error; return; }
                status.innerHTML = '<span style="color:var(--ps-success)">' + data.sampled + ' files sampled</span>';

                cbContainer.innerHTML = "";
                var fieldsWithData = [];
                data.fields.forEach(function(f) {
                    var lbl = document.createElement("label");
                    lbl.className = "form-check form-check-inline";
                    lbl.style.fontSize = "11px";

                    var cb = document.createElement("input");
                    cb.type = "checkbox";
                    cb.className = "form-check-input";
                    cb.value = f.name;
                    cb.dataset.count = f.count;

                    // Auto-check fields that have data
                    if (f.count > 0) {
                        cb.checked = true;
                        fieldsWithData.push(f.name);
                    }

                    cb.addEventListener("change", updateMrFieldsHidden);

                    var text = document.createElement("span");
                    text.className = "form-check-label";
                    var displayName = f.label || f.name;
                    if (f.count > 0) {
                        text.textContent = displayName + " (" + f.count + "/" + data.sampled + ")";
                        text.style.color = "var(--ps-text)";
                    } else {
                        text.textContent = displayName + " (0)";
                        text.style.color = "var(--ps-text-dim)";
                    }

                    lbl.appendChild(cb);
                    lbl.appendChild(text);
                    cbContainer.appendChild(lbl);
                });

                updateMrFieldsHidden();
            })
            .catch(function() { status.textContent = "Discovery failed"; });
    });

    function updateMrFieldsHidden() {
        var cbs = document.querySelectorAll("#mr-field-checkboxes input[type=checkbox]:checked");
        var selected = [];
        cbs.forEach(function(cb) { selected.push(cb.value); });
        document.getElementById("mr-fields-hidden").value = selected.join(",");
    }

    // ---- Quick Backup ----

    var btnQuickBackup = document.getElementById("btn-quick-backup");
    var btnCancelBackup = document.getElementById("btn-cancel-backup");
    var quickBackupStatus = document.getElementById("quick-backup-status");
    var folderBackupRow = document.getElementById("folder-backup-row");
    var _backupJobId = null;
    var _backupPollTimer = null;

    function showBackupRow() {
        if (folderBackupRow) folderBackupRow.style.cssText = "display:flex !important";
    }
    function hideBackupRow() {
        if (folderBackupRow) folderBackupRow.style.cssText = "display:none !important";
    }

    function _backupDone() {
        btnQuickBackup.disabled = false;
        if (btnCancelBackup) btnCancelBackup.style.display = "none";
        _backupJobId = null;
    }

    function _humanBytes(n) {
        if (n >= 1073741824) return (n / 1073741824).toFixed(2) + " GB";
        if (n >= 1048576) return (n / 1048576).toFixed(1) + " MB";
        if (n >= 1024) return (n / 1024).toFixed(0) + " KB";
        return n + " B";
    }

    function _startBackup(dir, recursive, compress, force) {
        btnQuickBackup.disabled = true;
        if (btnCancelBackup) btnCancelBackup.style.display = "";
        quickBackupStatus.innerHTML = '<i class="bi bi-hourglass-split spin"></i> Creating archive...';

        fetch("/api/quick_backup", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({path: dir, recursive: recursive, compress: compress, force: !!force})
        })
        .then(function(res) { return res.json(); })
        .then(function(data) {
            if (data.error) {
                quickBackupStatus.innerHTML = '<span style="color:var(--ps-danger)">' + escapeHtml(data.error) + '</span>';
                _backupDone();
                return;
            }
            _backupJobId = data.job_id;
            _backupPollTimer = setInterval(function() {
                fetch("/api/status/" + _backupJobId)
                    .then(function(r) { return r.json(); })
                    .then(function(d) {
                        if (d.status !== "running") {
                            clearInterval(_backupPollTimer);
                            _backupPollTimer = null;
                            _backupDone();
                            if (d.status === "done") {
                                quickBackupStatus.innerHTML = '<span style="color:var(--ps-success)"><i class="bi bi-check-circle"></i> ' + escapeHtml(data.archive) + '</span>' +
                                    (data.compression ? ' <span style="color:var(--ps-text-dim);font-size:10px">(' + escapeHtml(data.compression) + ')</span>' : '');
                            } else if (d.status === "cancelled") {
                                quickBackupStatus.innerHTML = '<span style="color:var(--ps-text-muted)">Cancelled — partial files cleaned up</span>';
                            } else {
                                // Surface the last line of the log so insufficient-space / tight-refused
                                // messages from the script show up in the status bar.
                                var tail = (d.log || "").trim().split("\n").slice(-3).join(" · ");
                                quickBackupStatus.innerHTML = '<span style="color:var(--ps-danger)" title="' +
                                    escapeHtml(tail) + '">Backup failed</span>';
                            }
                        }
                    });
            }, 1000);
        })
        .catch(function() {
            quickBackupStatus.innerHTML = '<span style="color:var(--ps-danger)">Request failed</span>';
            _backupDone();
        });
    }

    btnQuickBackup.addEventListener("click", function() {
        var dir = lastResolvedPath;
        if (!dir) { alert("Validate a folder first."); return; }
        var recursive = document.getElementById("backup-recursive-chk").checked;
        var compressSelect = document.getElementById("backup-compress-select");
        var compress = compressSelect ? compressSelect.value : "none";

        // Preflight: size + space + fs classification. Always runs before a
        // backup so the user sees what they're about to commit to.
        quickBackupStatus.innerHTML = '<i class="bi bi-hourglass-split spin"></i> Checking disk space...';
        btnQuickBackup.disabled = true;

        fetch("/api/backup/preflight", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({path: dir, recursive: recursive, compress: compress})
        })
        .then(function(r) { return r.json(); })
        .then(function(pre) {
            if (pre.error) {
                quickBackupStatus.innerHTML = '<span style="color:var(--ps-danger)">' + escapeHtml(pre.error) + '</span>';
                btnQuickBackup.disabled = false;
                return;
            }

            var modalEl = document.getElementById("backupConfirmModal");
            var bodyEl = document.getElementById("backup-preflight-body");
            var btnOk = document.getElementById("btn-backup-confirm");
            var statusColor = pre.status === "ok" ? "var(--ps-success)" :
                              pre.status === "tight" ? "var(--ps-warning, #e8b33f)" :
                              "var(--ps-danger)";
            var statusIcon = pre.status === "ok" ? "check-circle" :
                             pre.status === "tight" ? "exclamation-triangle" :
                             "x-octagon";
            var statusLabel = pre.status === "ok" ? "Ready" :
                              pre.status === "tight" ? "Tight — confirm to proceed" :
                              "Insufficient space";

            var html = '' +
                '<div style="font-size:13px;line-height:1.7">' +
                '  <div style="color:' + statusColor + ';font-weight:500;margin-bottom:8px">' +
                '    <i class="bi bi-' + statusIcon + '"></i> ' + statusLabel +
                '  </div>' +
                '  <div style="display:grid;grid-template-columns:auto 1fr;gap:4px 12px;color:var(--ps-text)">' +
                '    <span style="color:var(--ps-text-dim)">Source</span><span>' + _humanBytes(pre.size_bytes) + ' (' + pre.file_count + ' files)</span>' +
                '    <span style="color:var(--ps-text-dim)">Needed</span><span>' + _humanBytes(pre.required_bytes) + '</span>' +
                '    <span style="color:var(--ps-text-dim)">Available</span><span>' + _humanBytes(pre.available_bytes) + '</span>' +
                '    <span style="color:var(--ps-text-dim)">Safe reserve</span><span>' + _humanBytes(pre.safe_reserve_bytes) + ' (' + escapeHtml(pre.dest_fs || "unknown") + ')</span>' +
                '    <span style="color:var(--ps-text-dim)">Workers</span><span>' + pre.jobs + (pre.bundle ? " → single bundle" : " → loose parts") + '</span>' +
                '  </div>';
            if (pre.network_warning) {
                html += '<div style="margin-top:10px;padding:8px;background:rgba(232,179,63,0.12);border-left:2px solid var(--ps-warning,#e8b33f);color:var(--ps-text-dim);font-size:11px">' +
                        '<i class="bi bi-info-circle"></i> Network filesystem detected (' + escapeHtml(pre.network_warning) +
                        '). The backup will run normally but may take significantly longer than on local storage.' +
                        '</div>';
            }
            html += '</div>';
            bodyEl.innerHTML = html;

            // Enable/disable the proceed button based on status
            if (pre.status === "insufficient") {
                btnOk.disabled = true;
                btnOk.innerHTML = '<i class="bi bi-x-octagon"></i> Not enough space';
            } else {
                btnOk.disabled = false;
                btnOk.innerHTML = pre.status === "tight"
                    ? '<i class="bi bi-exclamation-triangle"></i> Proceed anyway'
                    : '<i class="bi bi-archive"></i> Start backup';
            }

            // Wire the proceed button (replace to clear old listeners)
            var newBtn = btnOk.cloneNode(true);
            btnOk.parentNode.replaceChild(newBtn, btnOk);
            newBtn.addEventListener("click", function() {
                bootstrap.Modal.getInstance(modalEl).hide();
                _startBackup(dir, recursive, compress, pre.status === "tight");
            });

            // Clean up status text when modal closes without proceeding
            modalEl.addEventListener("hidden.bs.modal", function _once() {
                modalEl.removeEventListener("hidden.bs.modal", _once);
                if (!_backupJobId) {
                    quickBackupStatus.innerHTML = "";
                    btnQuickBackup.disabled = false;
                }
            });

            new bootstrap.Modal(modalEl).show();
        })
        .catch(function() {
            quickBackupStatus.innerHTML = '<span style="color:var(--ps-danger)">Preflight failed</span>';
            btnQuickBackup.disabled = false;
        });
    });

    if (btnCancelBackup) {
        btnCancelBackup.addEventListener("click", function() {
            if (!_backupJobId) return;
            var jobId = _backupJobId;
            quickBackupStatus.innerHTML = '<i class="bi bi-hourglass-split spin"></i> Cancelling...';
            fetch("/api/cancel/" + jobId, {method: "POST"});
            // Let the status poller see the cancelled state + cleanup log.
            // Don't clear the poll timer or job id here — they'll tick once
            // more, pick up status=cancelled, and show the final message.
        });
    }

    // ---- Photo thumbnail grid ----

    var RAW_EXTENSIONS = [".dng",".nef",".cr2",".cr3",".arw",".orf",".rw2",".srw",".raf",".pef",".x3f"];

    function initThumbObserver() {
        if (thumbObserver) return;
        thumbObserver = new IntersectionObserver(function(entries) {
            entries.forEach(function(entry) {
                if (entry.isIntersecting) {
                    var img = entry.target;
                    img.src = img.dataset.src;
                    thumbObserver.unobserve(img);
                }
            });
        }, { rootMargin: "200px" });
    }

    function hidePhotoThumbs() {
        photoThumbsContainer.style.display = "none";
        photoThumbsGrid.innerHTML = "";
        photoThumbsFooter.innerHTML = "";
        thumbFiles = [];
        currentThumbPath = "";
        currentThumbPage = 1;
    }

    function fetchPhotoThumbs(resolvedPath, page) {
        if (!page) page = 1;
        currentThumbPath = resolvedPath;
        currentThumbPage = page;

        if (page === 1) {
            photoThumbsGrid.innerHTML = "";
            photoThumbsFooter.innerHTML = "";
            thumbFiles = [];
            photoThumbsHeader.textContent = "Loading thumbnails\u2026";
            photoThumbsContainer.style.display = "block";
        }

        fetch("/api/photos?path=" + encodeURIComponent(resolvedPath) + "&page=" + page + "&per_page=60")
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) {
                    photoThumbsHeader.textContent = data.error;
                    return;
                }
                photoThumbsHeader.textContent = "Photos (" + data.total + ")";
                renderPhotoThumbGrid(data.files, page > 1);
                thumbFiles = thumbFiles.concat(data.files);

                // Enrich thumbnails with catalog metadata (if catalog exists)
                enrichThumbsFromCatalog(resolvedPath, data.files);

                // Overlay stock compliance tags (if results exist)
                fetchStockComplianceResults(resolvedPath);

                // Load more button
                photoThumbsFooter.innerHTML = "";
                if (data.has_more) {
                    var btn = document.createElement("button");
                    btn.type = "button";
                    btn.className = "btn-load-more";
                    btn.textContent = "Load more (" + (data.total - thumbFiles.length) + " remaining)";
                    btn.addEventListener("click", function() {
                        fetchPhotoThumbs(resolvedPath, page + 1);
                    });
                    photoThumbsFooter.appendChild(btn);
                }
            })
            .catch(function(err) {
                photoThumbsHeader.textContent = "Failed to load photos";
            });
    }

    function renderPhotoThumbGrid(files, append) {
        initThumbObserver();
        var frag = document.createDocumentFragment();
        var startIdx = thumbFiles.length;  // index offset for preview modal

        files.forEach(function(file, i) {
            var item = document.createElement("div");
            item.className = "photo-thumb-item";
            item.dataset.idx = startIdx + i;
            item.dataset.filepath = file.path;
            item.title = file.name;

            var isRaw = RAW_EXTENSIONS.indexOf(file.ext) !== -1;
            var img = document.createElement("img");
            img.alt = file.name;
            img.dataset.src = "/api/thumbnail?path=" + encodeURIComponent(file.path) + "&size=200";
            img.src = "";
            img.loading = "lazy";
            item.appendChild(img);
            thumbObserver.observe(img);

            if (isRaw) {
                var badge = document.createElement("span");
                badge.className = "thumb-badge";
                badge.textContent = file.ext.substring(1).toUpperCase();
                item.appendChild(badge);
            }

            // Always show filename under thumbnail
            var metaDiv = document.createElement("div");
            metaDiv.className = "thumb-meta";
            var fnDiv = document.createElement("div");
            fnDiv.className = "thumb-meta-filename";
            fnDiv.textContent = file.name;
            metaDiv.appendChild(fnDiv);
            item.appendChild(metaDiv);

            item.addEventListener("click", function() {
                var idx = parseInt(item.dataset.idx, 10);
                psEmit("ps:photo", {path: file.path, name: file.name, ext: file.ext,
                                    list: thumbFiles.map(function(f) { return f.path; }), index: idx});
            });
            item.addEventListener("dblclick", function() {
                openThumbPreview(parseInt(item.dataset.idx, 10));
            });

            frag.appendChild(item);
        });

        photoThumbsGrid.appendChild(frag);
    }

    // Pick the best photo summary from EXIF fields.
    // The technical summary written by extract_photo_summary.sh uses "|" separators
    // (e.g. "NIKON Z 9 | 24-70mm | ISO 400 | f/9 | ...").
    // Returns the field with the most "|"-separated segments, or "" if neither has any.
    function _bestSummary(meta) {
        var desc = meta.image_description || "";
        var comment = meta.user_comment || "";
        // Strip the "ASCII" charset prefix that EXIF UserComment sometimes has
        if (comment.indexOf("ASCII") === 0) comment = comment.replace(/^ASCII\s*/, "");
        var descPipes = desc.split("|").length;
        var commentPipes = comment.split("|").length;
        if (descPipes >= commentPipes && descPipes > 1) return desc;
        if (commentPipes > 1) return comment;
        return desc || comment;
    }

    function _applyThumbSummaries(itemSelector, resultMap, keyFn) {
        document.querySelectorAll(itemSelector).forEach(function(item) {
            if (item.querySelector(".thumb-meta-summary")) return;
            var key = keyFn(item);
            var meta = key ? resultMap[key] : null;
            if (!meta) return;

            var metaDiv = item.querySelector(".thumb-meta");
            if (!metaDiv) {
                metaDiv = document.createElement("div");
                metaDiv.className = "thumb-meta";
                item.appendChild(metaDiv);
            }

            var summary = _bestSummary(meta);
            if (summary) {
                var sumDiv = document.createElement("div");
                sumDiv.className = "thumb-meta-summary";
                sumDiv.textContent = summary;
                metaDiv.appendChild(sumDiv);
            } else {
                var parts = [];
                if (meta.model) parts.push(meta.model);
                if (meta.date_time_original) parts.push(meta.date_time_original.split(" ")[0]);
                if (meta.focal_length) parts.push(meta.focal_length + "mm");
                if (meta.f_number) parts.push("f/" + meta.f_number);
                if (meta.iso) parts.push("ISO " + meta.iso);
                if (parts.length > 0) {
                    var sumDiv2 = document.createElement("div");
                    sumDiv2.className = "thumb-meta-summary";
                    sumDiv2.textContent = parts.join(" \u00b7 ");
                    metaDiv.appendChild(sumDiv2);
                }
            }

            var tooltip = meta.caption || meta.headline || "";
            if (tooltip) item.title = tooltip;
        });
    }

    function enrichThumbsFromCatalog(resolvedPath, files) {
        var paths = files.map(function(f) { return f.path; });

        // Try catalog lookup first
        fetch("/api/catalog/lookup", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({path: resolvedPath, files: paths})
        })
        .then(function(res) { return res.json(); })
        .then(function(data) {
            if (data.results && Object.keys(data.results).length > 0) {
                _applyThumbSummaries(".photo-thumb-item", data.results, function(item) {
                    return item.dataset.filepath;
                });
                return;
            }
            // No catalog — fall back to reading EXIF directly from files
            _enrichThumbsFromExif(paths);
        })
        .catch(function() {
            _enrichThumbsFromExif(paths);
        });
    }

    function _enrichThumbsFromExif(paths) {
        if (!paths || paths.length === 0) return;
        fetch("/api/search_meta", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({files: paths})
        })
        .then(function(res) { return res.json(); })
        .then(function(data) {
            if (!data.results || data.results.length === 0) return;
            // Build a map by SourceFile path
            var byPath = {};
            data.results.forEach(function(r) {
                byPath[r.file] = {
                    image_description: r.description || "",
                    user_comment: r.comment || "",
                    caption: r.caption || "",
                    headline: r.headline || "",
                };
            });
            _applyThumbSummaries(".photo-thumb-item", byPath, function(item) {
                return item.dataset.filepath;
            });
        })
        .catch(function() {});
    }

    function openThumbPreview(idx) {
        if (idx < 0 || idx >= thumbFiles.length) return;
        var file = thumbFiles[idx];
        var modalEl = document.getElementById("photoPreviewModal");
        var modal = bootstrap.Modal.getOrCreateInstance(modalEl);
        var previewImg = document.getElementById("photo-preview-img");
        var footer = document.getElementById("photo-preview-footer");
        var spinner = modalEl.querySelector(".preview-loading");

        // Hide old image and show spinner
        previewImg.src = "";
        previewImg.style.display = "none";
        previewImg.alt = file.name;
        if (spinner) spinner.style.display = "flex";

        var loader = new Image();
        loader.onload = function() {
            previewImg.src = loader.src;
            previewImg.style.display = "block";
            if (spinner) spinner.style.display = "none";
        };
        loader.onerror = function() {
            previewImg.alt = "Failed to load: " + file.name;
            if (spinner) spinner.style.display = "none";
        };
        loader.src = "/api/thumbnail?path=" + encodeURIComponent(file.path) + "&size=1200";

        // Footer: full path first, then fetch metadata
        footer.innerHTML = "";
        if (file.path) {
            var pathEl = document.createElement("div");
            pathEl.className = "preview-meta-filepath";
            pathEl.textContent = '"' + file.path + '"';
            footer.appendChild(pathEl);
        }

        // Title: filename only
        document.getElementById("photo-preview-title").textContent = file.name;

        // Fetch metadata for the footer (headline, caption, description, keywords)
        fetch("/api/search_meta", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({files: [file.path]})
        })
        .then(function(res) { return res.json(); })
        .then(function(data) {
            if (!data.results || data.results.length === 0) return;
            var m = data.results[0];
            var fields = [];
            if (m.headline) fields.push(["Headline", m.headline]);
            if (m.description) fields.push(["Description", m.description]);
            if (m.caption) fields.push(["Caption", m.caption]);
            if (m.comment) fields.push(["Summary", m.comment]);
            if (m.keywords) fields.push(["Keywords", m.keywords]);
            fields.forEach(function(pair) {
                var div = document.createElement("div");
                div.className = "preview-meta-field";
                var label = document.createElement("span");
                label.className = "preview-meta-label";
                label.textContent = pair[0];
                div.appendChild(label);
                div.appendChild(document.createTextNode(pair[1]));
                footer.appendChild(div);
            });
        })
        .catch(function() {});

        // Store current file path for metadata/download buttons
        modalEl.dataset.currentPath = file.path;
        updateDownloadButton(file.path);

        // Reset rotation
        _previewRotation = 0;
        document.getElementById("photo-preview-img").style.transform = "";

        // Hide metadata panel on new preview
        document.getElementById("preview-metadata-panel").style.display = "none";

        modal.show();
    }

    // ---- Preview EXIF/IPTC metadata buttons ----

    function loadFileMetadata(group) {
        var modalEl = document.getElementById("photoPreviewModal");
        var filePath = modalEl.dataset.currentPath;
        if (!filePath) return;

        var panel = document.getElementById("preview-metadata-panel");
        var title = document.getElementById("preview-metadata-title");
        var content = document.getElementById("preview-metadata-content");

        title.textContent = group.toUpperCase() + " Data";
        content.innerHTML = '<span class="text-muted"><i class="bi bi-hourglass-split"></i> Loading...</span>';
        panel.style.display = "block";

        fetch("/api/file_metadata?path=" + encodeURIComponent(filePath) + "&group=" + group)
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) {
                    content.innerHTML = '<span style="color:var(--ps-danger)">' + escapeHtml(data.error) + '</span>';
                    return;
                }
                var meta = data.metadata || {};
                var keys = Object.keys(meta);
                if (keys.length === 0) {
                    content.innerHTML = '<span class="text-muted">No ' + group.toUpperCase() + ' data found</span>';
                    return;
                }

                var html = '<table>';
                keys.sort().forEach(function(key) {
                    var val = meta[key];
                    if (val === null || val === undefined || val === "") return;
                    // Strip group prefix from key (e.g. "EXIF:Make" -> "Make")
                    var label = key.replace(/^[A-Z]+:/, "");
                    var display = typeof val === "object" ? JSON.stringify(val) : String(val);
                    html += '<tr><td>' + escapeHtml(label) + '</td><td>' + escapeHtml(display) + '</td></tr>';
                });
                html += '</table>';
                content.innerHTML = html;
            })
            .catch(function() {
                content.innerHTML = '<span style="color:var(--ps-danger)">Failed to load metadata</span>';
            });
    }

    document.getElementById("btn-show-exif").addEventListener("click", function() {
        loadFileMetadata("exif");
    });

    document.getElementById("btn-show-iptc").addEventListener("click", function() {
        loadFileMetadata("iptc");
    });

    document.getElementById("btn-close-metadata").addEventListener("click", function() {
        document.getElementById("preview-metadata-panel").style.display = "none";
    });

    // ---- Preview download button ----

    function updateDownloadButton(filePath) {
        var btn = document.getElementById("btn-download-preview");
        if (btn && filePath) {
            btn.href = "/api/download?path=" + encodeURIComponent(filePath);
        }
    }

    // ---- Preview image rotation ----

    var _previewRotation = 0;

    document.getElementById("btn-rotate-preview").addEventListener("click", function() {
        _previewRotation = (_previewRotation + 270) % 360;
        var img = document.getElementById("photo-preview-img");
        if (_previewRotation === 0) {
            img.style.transform = "";
        } else if (_previewRotation === 90 || _previewRotation === 270) {
            // At 90/270 the image is sideways — scale to fit within the container
            // Use the aspect ratio to calculate the right scale factor
            var ratio = img.naturalHeight ? (img.naturalWidth / img.naturalHeight) : 1;
            var scale = ratio > 1 ? (1 / ratio) : ratio;
            img.style.transform = "rotate(" + _previewRotation + "deg) scale(" + scale.toFixed(4) + ")";
        } else {
            img.style.transform = "rotate(" + _previewRotation + "deg)";
        }
    });

    // ---- Content View Tabs ----

    function initContentViewTabs() {
        document.querySelectorAll(".content-tab").forEach(function(tab) {
            tab.addEventListener("click", function() {
                if (tab.disabled) return;
                switchContentView(tab.dataset.view);
            });
        });
    }

    function switchContentView(view) {
        activeContentView = view;
        document.querySelectorAll(".content-tab").forEach(function(t) {
            t.classList.toggle("active", t.dataset.view === view);
        });
        // Toggle inner content views — the parent container stays visible
        var showThumbs = (view === "thumbs") ? "" : "none";
        photoThumbsHeader.style.display = showThumbs;
        photoThumbsGrid.style.display = showThumbs;
        photoThumbsFooter.style.display = showThumbs;
        document.getElementById("map-view").style.display = (view === "map") ? "block" : "none";
        document.getElementById("blur-view").style.display = (view === "blur") ? "block" : "none";

        if (view === "map" && !mapInitialized && currentThumbPath) {
            initMap();
            loadMapData(currentThumbPath);
        }
        if (view === "map" && mapInstance) {
            mapInstance.invalidateSize();
        }
        if (view === "blur" && currentThumbPath) {
            loadBlurResults(currentThumbPath);
        }
    }

    function showContentViewTabs() {
        contentViewTabs.style.display = "flex";
    }

    function hideContentViewTabs() {
        contentViewTabs.style.display = "none";
        activeContentView = "thumbs";
        document.querySelectorAll(".content-tab").forEach(function(t) {
            t.classList.toggle("active", t.dataset.view === "thumbs");
        });
        photoThumbsHeader.style.display = "";
        photoThumbsGrid.style.display = "";
        photoThumbsFooter.style.display = "";
        document.getElementById("map-view").style.display = "none";
        document.getElementById("blur-view").style.display = "none";
    }

    initContentViewTabs();

    // ---- GPS Map View ----

    var CAMERA_COLORS = [
        "#d4845e", "#e09570", "#c9a227", "#6b9b6b", "#7ba3c9",
        "#b07bc9", "#c97b8e", "#8bc97b", "#c9b07b", "#7bc9c2"
    ];

    function getCameraColor(camera) {
        if (!camera) camera = "Unknown";
        if (!cameraColorMap[camera]) {
            cameraColorMap[camera] = CAMERA_COLORS[cameraColorIndex % CAMERA_COLORS.length];
            cameraColorIndex++;
        }
        return cameraColorMap[camera];
    }

    function createColoredIcon(color) {
        return L.divIcon({
            className: "ps-map-marker",
            html: '<div style="background:' + color + ';width:12px;height:12px;border-radius:50%;border:2px solid #fff;box-shadow:0 1px 3px rgba(0,0,0,0.4)"></div>',
            iconSize: [12, 12],
            iconAnchor: [6, 6]
        });
    }

    function resetMapState() {
        mapInitialized = false;
        currentMapPath = "";
        cameraColorMap = {};
        cameraColorIndex = 0;
        if (mapMarkers) mapMarkers.clearLayers();
        if (mapInstance) { mapInstance.remove(); mapInstance = null; mapMarkers = null; }
    }

    function initMap() {
        var container = document.getElementById("map-container");
        container.classList.toggle("ps-darken-tiles", !!window.PS_CONFIG.darkenTiles);
        mapInstance = L.map(container).setView([20, 0], 2);
        // Tile source comes from the server (PHOTOSHELL_TILE_URL); CARTO's
        // free dark tiles now require an API key.
        L.tileLayer(window.PS_CONFIG.tileUrl, {
            attribution: window.PS_CONFIG.tileAttribution,
            maxZoom: 19
        }).addTo(mapInstance);
        mapMarkers = L.markerClusterGroup();
        mapInstance.addLayer(mapMarkers);
        mapInitialized = true;
    }

    function loadMapData(resolvedPath) {
        if (currentMapPath === resolvedPath && mapMarkers && mapMarkers.getLayers().length > 0) return;
        currentMapPath = resolvedPath;

        var banner = document.getElementById("map-coverage-banner");
        banner.textContent = "Loading GPS data\u2026";

        fetch("/api/gps_data?path=" + encodeURIComponent(resolvedPath))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) {
                    banner.textContent = data.error;
                    return;
                }
                banner.textContent = data.gps_photos + " of " + data.total_photos + " photos have GPS coordinates";

                var badge = document.getElementById("map-count-badge");
                badge.textContent = data.gps_photos;
                badge.style.display = data.gps_photos > 0 ? "inline" : "none";

                renderMapMarkers(data.markers);
            })
            .catch(function() {
                banner.textContent = "Failed to load GPS data";
            });
    }

    function renderMapMarkers(markers) {
        mapMarkers.clearLayers();
        if (markers.length === 0) return;

        var bounds = [];
        markers.forEach(function(m) {
            var color = getCameraColor(m.camera);
            var icon = createColoredIcon(color);
            var marker = L.marker([m.lat, m.lng], { icon: icon });

            var tooltipHtml = '<div class="ps-map-tooltip">'
                + '<img src="/api/thumbnail?path=' + encodeURIComponent(m.path) + '&size=120" '
                + 'style="width:120px;border-radius:3px;margin-bottom:4px;display:block">'
                + '<div style="font-weight:600;font-size:11px">' + escapeHtml(m.filename) + '</div>'
                + (m.date ? '<div style="font-size:10px;color:#888">' + escapeHtml(formatExifDate(m.date)) + '</div>' : '')
                + (m.camera ? '<div style="font-size:10px;color:#888">' + escapeHtml(m.camera) + '</div>' : '')
                + '</div>';

            marker.bindPopup(tooltipHtml, { maxWidth: 160, className: "ps-map-popup" });
            mapMarkers.addLayer(marker);
            bounds.push([m.lat, m.lng]);
        });

        if (bounds.length > 0) {
            mapInstance.fitBounds(bounds, { padding: [30, 30] });
        }
    }

    function checkBlurResultsAvailable(resolvedPath) {
        fetch("/api/blur_results?path=" + encodeURIComponent(resolvedPath))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                document.getElementById("tab-blur").disabled = !data.has_results;
            })
            .catch(function() {
                document.getElementById("tab-blur").disabled = true;
            });
    }

    // ---- Blur Before/After ----

    function loadBlurResults(resolvedPath) {
        fetch("/api/blur_results?path=" + encodeURIComponent(resolvedPath))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (!data.has_results || !data.scenes || data.scenes.length === 0) {
                    document.getElementById("blur-empty-state").style.display = "flex";
                    document.getElementById("blur-comparison").style.display = "none";
                    return;
                }
                document.getElementById("blur-empty-state").style.display = "none";
                document.getElementById("blur-comparison").style.display = "block";
                blurScenes = data.scenes.filter(function(s) {
                    return s.analyzed && s.analyzed.length >= 2;
                });
                if (blurScenes.length === 0) {
                    document.getElementById("blur-empty-state").style.display = "flex";
                    document.getElementById("blur-comparison").style.display = "none";
                    return;
                }
                renderBlurSceneNav();
                renderBlurScene(0);
            })
            .catch(function() {
                document.getElementById("blur-empty-state").style.display = "flex";
                document.getElementById("blur-comparison").style.display = "none";
            });
    }

    function renderBlurSceneNav() {
        var nav = document.getElementById("blur-scene-nav");
        nav.innerHTML = "";
        if (blurScenes.length <= 1) return;

        // Prev button
        var btnPrev = document.createElement("button");
        btnPrev.type = "button";
        btnPrev.className = "blur-scene-btn blur-scene-arrow";
        btnPrev.innerHTML = '<i class="bi bi-chevron-left"></i>';
        btnPrev.title = "Previous scene";
        btnPrev.addEventListener("click", function() {
            if (currentBlurScene > 0) {
                renderBlurScene(currentBlurScene - 1);
                updateBlurSceneNav();
            }
        });
        nav.appendChild(btnPrev);

        // Scene dropdown
        var select = document.createElement("select");
        select.className = "blur-scene-select";
        select.id = "blur-scene-select";
        blurScenes.forEach(function(scene, i) {
            var opt = document.createElement("option");
            opt.value = i;
            opt.textContent = "Scene " + (i + 1) + " of " + blurScenes.length + " (" + scene.analyzed.length + " photos)";
            select.appendChild(opt);
        });
        select.addEventListener("change", function() {
            renderBlurScene(parseInt(select.value, 10));
            updateBlurSceneNav();
        });
        nav.appendChild(select);

        // Next button
        var btnNext = document.createElement("button");
        btnNext.type = "button";
        btnNext.className = "blur-scene-btn blur-scene-arrow";
        btnNext.innerHTML = '<i class="bi bi-chevron-right"></i>';
        btnNext.title = "Next scene";
        btnNext.addEventListener("click", function() {
            if (currentBlurScene < blurScenes.length - 1) {
                renderBlurScene(currentBlurScene + 1);
                updateBlurSceneNav();
            }
        });
        nav.appendChild(btnNext);
    }

    function updateBlurSceneNav() {
        var select = document.getElementById("blur-scene-select");
        if (select) select.value = currentBlurScene;
    }

    function renderBlurScene(sceneIndex) {
        currentBlurScene = sceneIndex;
        var scene = blurScenes[sceneIndex];
        if (!scene || !scene.analyzed || scene.analyzed.length < 2) return;

        var sorted = scene.analyzed.slice().sort(function(a, b) { return a.score - b.score; });
        var blurriest = sorted[0];
        var sharpest = sorted[sorted.length - 1];

        document.getElementById("blur-img-left").src = "/api/thumbnail?path=" + encodeURIComponent(blurriest.path) + "&size=2400";
        document.getElementById("blur-img-right").src = "/api/thumbnail?path=" + encodeURIComponent(sharpest.path) + "&size=2400";

        setBlurSliderPosition(50);
        renderBlurFilmstrip(scene);
    }

    function renderBlurFilmstrip(scene) {
        var filmstrip = document.getElementById("blur-filmstrip");
        filmstrip.innerHTML = "";
        if (!scene.analyzed) return;

        var sorted = scene.analyzed.slice().sort(function(a, b) { return a.score - b.score; });
        sorted.forEach(function(item) {
            var thumb = document.createElement("div");
            thumb.className = "blur-filmstrip-item";
            if (item.filename === scene.selected) {
                thumb.classList.add("selected");
            }

            var img = document.createElement("img");
            img.src = "/api/thumbnail?path=" + encodeURIComponent(item.path) + "&size=120";
            img.alt = item.filename;
            thumb.appendChild(img);

            var scoreBadge = document.createElement("span");
            scoreBadge.className = "blur-score-badge";
            scoreBadge.textContent = item.score;
            thumb.appendChild(scoreBadge);

            thumb.addEventListener("click", function() {
                // Click filmstrip item to set as right (sharp) comparison image
                document.getElementById("blur-img-right").src = "/api/thumbnail?path=" + encodeURIComponent(item.path) + "&size=2400";
            });

            filmstrip.appendChild(thumb);
        });
    }

    function setBlurSliderPosition(pct) {
        pct = Math.max(0, Math.min(100, pct));
        document.getElementById("blur-slider-handle").style.left = pct + "%";
        document.getElementById("blur-slider-right").style.clipPath = "inset(0 0 0 " + pct + "%)";
    }

    function initBlurSlider() {
        var handle = document.getElementById("blur-slider-handle");
        var container = document.getElementById("blur-slider-container");

        function onMove(clientX) {
            var rect = container.getBoundingClientRect();
            var pct = ((clientX - rect.left) / rect.width) * 100;
            setBlurSliderPosition(pct);
        }

        handle.addEventListener("mousedown", function(e) {
            e.preventDefault();
            blurSliderDragging = true;
        });

        document.addEventListener("mousemove", function(e) {
            if (!blurSliderDragging) return;
            onMove(e.clientX);
        });

        document.addEventListener("mouseup", function() {
            blurSliderDragging = false;
        });

        handle.addEventListener("touchstart", function() {
            blurSliderDragging = true;
        }, { passive: true });

        document.addEventListener("touchmove", function(e) {
            if (!blurSliderDragging) return;
            onMove(e.touches[0].clientX);
        }, { passive: true });

        document.addEventListener("touchend", function() {
            blurSliderDragging = false;
        });

        container.addEventListener("click", function(e) {
            if (e.target === handle || handle.contains(e.target)) return;
            onMove(e.clientX);
        });
    }

    initBlurSlider();

    // Validate on button click
    btnValidate.addEventListener("click", function() {
        validateFolder(photoDirInput.value.trim());
    });

    // Auto-validate after typing stops (debounced 600ms)
    photoDirInput.addEventListener("input", function() {
        clearTimeout(validateTimer);
        var val = photoDirInput.value.trim();
        if (!val) {
            setFolderStatus("");
            hideFolderMetaStats();
            hidePhotoThumbs();
            hideContentViewTabs();
            hideBackupRow();
            photoDirInput.classList.remove("is-valid", "is-invalid");
            folderValid = false;
            updateHeaderMeta(null);
            return;
        }
        validateTimer = setTimeout(function() {
            validateFolder(val);
        }, 600);
    });

    // Validate immediately on paste (skip the 600ms debounce)
    photoDirInput.addEventListener("paste", function() {
        clearTimeout(validateTimer);
        setTimeout(function() {
            var val = photoDirInput.value.trim();
            if (val) validateFolder(val);
        }, 0);
    });

    // ---- Folder Browser ----

    var browserShowHidden = document.getElementById("browser-show-hidden");

    var browserDriveBar = null;
    var browserBreadcrumb = null;

    function ensureBrowserChrome() {
        if (browserDriveBar) return;
        var container = browserList.parentElement;
        var refNode = browserList;

        browserDriveBar = document.createElement("div");
        browserDriveBar.id = "browser-drive-bar";
        browserDriveBar.className = "browser-drive-bar";
        browserDriveBar.style.display = "none";
        container.insertBefore(browserDriveBar, refNode);

        browserBreadcrumb = document.createElement("div");
        browserBreadcrumb.id = "browser-breadcrumb";
        browserBreadcrumb.className = "browser-breadcrumb";
        container.insertBefore(browserBreadcrumb, refNode);
    }

    function browseToPath(path) {
        ensureBrowserChrome();
        browserList.innerHTML = '<div class="text-muted p-3"><i class="bi bi-hourglass-split"></i> Loading (network mounts may take a moment)...</div>';
        browserPathInput.value = path;

        var url = "/api/browse?path=" + encodeURIComponent(path);
        if (browserShowHidden && browserShowHidden.checked) {
            url += "&hidden=1";
        }
        fetch(url)
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) {
                    browserList.innerHTML = '<div class="text-danger p-3">'
                        + '<i class="bi bi-exclamation-triangle"></i> '
                        + escapeHtml(data.error) + '</div>';
                    return;
                }

                browserPathInput.value = data.current;

                // Drive bar (Windows / WSL)
                if (data.drives && data.drives.length > 0) {
                    var isWsl = data.platform === "wsl";
                    var driveHtml = '<span class="drive-label"><i class="bi bi-hdd"></i></span>';
                    for (var d = 0; d < data.drives.length; d++) {
                        var drv = data.drives[d];
                        var drvLetter = drv.charAt(0).toLowerCase();
                        var active = "";
                        if (isWsl) {
                            active = data.current.toLowerCase().startsWith("/mnt/" + drvLetter)
                                ? " drive-active" : "";
                        } else {
                            active = data.current.toUpperCase().startsWith(drv.toUpperCase())
                                ? " drive-active" : "";
                        }
                        driveHtml += '<button type="button" class="drive-btn' + active
                            + '" data-drive="' + escapeAttr(drv) + '">'
                            + escapeHtml(drv) + '</button>';
                    }
                    browserDriveBar.innerHTML = driveHtml;
                    browserDriveBar.style.display = "flex";
                    browserDriveBar.querySelectorAll(".drive-btn").forEach(function(btn) {
                        btn.addEventListener("click", function() {
                            browseToPath(btn.dataset.drive + "/");
                        });
                    });
                } else {
                    browserDriveBar.style.display = "none";
                }

                // Breadcrumb
                if (data.breadcrumb && data.breadcrumb.length > 0) {
                    var bcHtml = "";
                    for (var b = 0; b < data.breadcrumb.length; b++) {
                        var seg = data.breadcrumb[b];
                        if (b > 0) bcHtml += '<span class="bc-sep"><i class="bi bi-chevron-right"></i></span>';
                        var isLast = (b === data.breadcrumb.length - 1);
                        bcHtml += '<span class="bc-seg' + (isLast ? " bc-current" : "")
                            + '" data-path="' + escapeAttr(seg.path) + '">'
                            + escapeHtml(seg.name) + '</span>';
                    }
                    browserBreadcrumb.innerHTML = bcHtml;
                    browserBreadcrumb.style.display = "flex";
                    browserBreadcrumb.querySelectorAll(".bc-seg:not(.bc-current)").forEach(function(el) {
                        el.addEventListener("click", function() {
                            browseToPath(el.dataset.path);
                        });
                    });
                } else {
                    browserBreadcrumb.innerHTML = "";
                }

                var html = "";

                // Warning banner
                if (data.warning) {
                    html += '<div class="browser-warning">'
                         + '<i class="bi bi-exclamation-triangle"></i> '
                         + escapeHtml(data.warning) + '</div>';
                }

                // Parent directory link
                if (data.parent) {
                    html += '<div class="browser-item browser-parent" data-path="' +
                            escapeAttr(data.parent) + '">' +
                            '<i class="bi bi-arrow-up-circle"></i> ..' +
                            '</div>';
                }

                // Subdirectories
                if (data.dirs.length === 0 && !data.parent) {
                    html += '<div class="text-muted p-3">No subdirectories</div>';
                }

                for (var i = 0; i < data.dirs.length; i++) {
                    var dirEntry = data.dirs[i];
                    var dirName = typeof dirEntry === "string" ? dirEntry : dirEntry.name;
                    var fullPath = typeof dirEntry === "string" ? dirEntry : dirEntry.path;
                    html += '<div class="browser-item" data-path="' + escapeAttr(fullPath) + '">' +
                            '<i class="bi bi-folder-fill" style="color:var(--ps-text-dim)"></i> ' +
                            escapeHtml(dirName) +
                            '</div>';
                }

                browserList.innerHTML = html;

                browserList.querySelectorAll(".browser-item").forEach(function(el) {
                    el.addEventListener("click", function() {
                        browseToPath(el.dataset.path);
                    });
                });
            })
            .catch(function() {
                browserList.innerHTML = '<div class="text-danger p-3">Failed to load directory</div>';
            });
    }

    function escapeHtml(str) {
        var div = document.createElement("div");
        div.appendChild(document.createTextNode(str));
        return div.innerHTML;
    }

    function escapeAttr(str) {
        return str.replace(/&/g, "&amp;").replace(/"/g, "&quot;")
                  .replace(/'/g, "&#39;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    }

    btnBrowse.addEventListener("click", function() {
        var startPath = photoDirInput.value.trim() || "/";
        browseToPath(startPath);
        browserModal.show();
    });

    browserGoBtn.addEventListener("click", function() {
        browseToPath(browserPathInput.value.trim() || "/");
    });

    browserShowHidden.addEventListener("change", function() {
        var current = browserPathInput.value.trim() || "/";
        browseToPath(current);
    });

    browserPathInput.addEventListener("keydown", function(e) {
        if (e.key === "Enter") {
            e.preventDefault();
            browseToPath(browserPathInput.value.trim() || "/");
        }
    });

    browserPathInput.addEventListener("paste", function() {
        setTimeout(function() {
            var val = browserPathInput.value.trim();
            if (val) browseToPath(val);
        }, 0);
    });

    // Track which input the folder browser was opened for.
    var browserTarget = null;

    browserSelectBtn.addEventListener("click", function() {
        var selected = browserPathInput.value.trim();
        if (selected) {
            if (browserTarget === "backup-dest") {
                document.getElementById("backup-dest").value = selected;
            } else if (browserTarget === "search-dir") {
                document.getElementById("search-dir").value = selected;
                validateSearchDir(selected);
            } else if (browserTarget === "search-copy") {
                document.getElementById("search-copy-to").value = selected;
            } else {
                photoDirInput.value = selected;
                validateFolder(selected);
            }
        }
        browserTarget = null;
        browserModal.hide();
    });

    // ---- Search directory browse + validate ----

    var searchDirBrowseBtn = document.getElementById("btn-search-browse-dir");
    var searchDirValidateBtn = document.getElementById("btn-search-validate-dir");
    var searchCopyBrowseBtn = document.getElementById("btn-search-browse-copy");
    var searchDirStatus = document.getElementById("search-dir-status");

    if (searchDirBrowseBtn) {
        searchDirBrowseBtn.addEventListener("click", function() {
            browserTarget = "search-dir";
            var searchDir = document.getElementById("search-dir");
            var startPath = searchDir.value.trim() || photoDirInput.value.trim() || "/";
            browseToPath(startPath);
            browserModal.show();
        });
    }

    if (searchCopyBrowseBtn) {
        searchCopyBrowseBtn.addEventListener("click", function() {
            browserTarget = "search-copy";
            var copyTo = document.getElementById("search-copy-to");
            var startPath = copyTo.value.trim() || photoDirInput.value.trim() || "/";
            browseToPath(startPath);
            browserModal.show();
        });
    }

    function validateSearchDir(path) {
        if (!searchDirStatus) return;
        if (!path) { searchDirStatus.innerHTML = ""; return; }
        searchDirStatus.innerHTML = '<span class="text-muted"><i class="bi bi-arrow-repeat"></i> Checking...</span>';
        fetch("/api/validate_folder?path=" + encodeURIComponent(path))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.valid) {
                    var msg = '<span style="color:var(--ps-success)"><i class="bi bi-check-circle-fill"></i> Valid</span>';
                    if (data.photo_count !== undefined) {
                        msg += ' <span class="text-muted">(' + data.photo_count + ' photos)</span>';
                    }
                    if (data.warning) {
                        msg += '<br><span style="color:var(--ps-warning);font-size:11px"><i class="bi bi-exclamation-triangle"></i> ' + data.warning + '</span>';
                    }
                    if (data.path) {
                        msg += '<br><span class="text-muted" style="font-size:11px">(resolved: ' + data.path + ')</span>';
                    }
                    searchDirStatus.innerHTML = msg;
                } else {
                    searchDirStatus.innerHTML = '<span style="color:var(--ps-danger)"><i class="bi bi-x-circle-fill"></i> ' + (data.reason || "Invalid directory") + '</span>';
                }
            })
            .catch(function() {
                searchDirStatus.innerHTML = '<span style="color:var(--ps-danger)"><i class="bi bi-x-circle-fill"></i> Validation failed</span>';
            });
    }

    if (searchDirValidateBtn) {
        searchDirValidateBtn.addEventListener("click", function() {
            validateSearchDir(document.getElementById("search-dir").value.trim());
        });
    }

    var searchCopyValidateBtn = document.getElementById("btn-search-validate-copy");
    var searchCopyStatus = document.getElementById("search-copy-status");

    function validateSearchCopy(path) {
        if (!searchCopyStatus) return;
        if (!path) { searchCopyStatus.innerHTML = ""; return; }
        searchCopyStatus.innerHTML = '<span class="text-muted"><i class="bi bi-arrow-repeat"></i> Checking...</span>';
        fetch("/api/validate_folder?path=" + encodeURIComponent(path))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.valid) {
                    var msg = '<span style="color:var(--ps-success)"><i class="bi bi-check-circle-fill"></i> Valid</span>';
                    if (data.path) {
                        msg += ' <span class="text-muted" style="font-size:11px">(resolved: ' + data.path + ')</span>';
                    }
                    searchCopyStatus.innerHTML = msg;
                } else {
                    searchCopyStatus.innerHTML = '<span style="color:var(--ps-danger)"><i class="bi bi-x-circle-fill"></i> ' + (data.reason || "Invalid directory") + '</span>';
                }
            })
            .catch(function() {
                searchCopyStatus.innerHTML = '<span style="color:var(--ps-danger)"><i class="bi bi-x-circle-fill"></i> Validation failed</span>';
            });
    }

    if (searchCopyValidateBtn) {
        searchCopyValidateBtn.addEventListener("click", function() {
            validateSearchCopy(document.getElementById("search-copy-to").value.trim());
        });
    }

    // ---- Ollama model discovery ----

    var ollamaModelsFetched = false;

    function fetchOllamaModels() {
        if (ollamaModelsFetched) return;
        ollamaModelsFetched = true;

        var selects = document.querySelectorAll(".ollama-model-select");
        var statuses = document.querySelectorAll(".ollama-model-status");
        statuses.forEach(function(s) {
            s.innerHTML = '<span class="text-muted"><i class="bi bi-arrow-repeat"></i> Loading models...</span>';
        });

        fetch("/api/ollama_models")
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) {
                    statuses.forEach(function(s) {
                        s.innerHTML = '<span style="color:var(--ps-danger)"><i class="bi bi-x-circle"></i> ' + data.error + '</span>';
                    });
                    ollamaModelsFetched = false;
                    return;
                }
                var models = data.models || [];
                if (models.length === 0) {
                    statuses.forEach(function(s) {
                        s.innerHTML = '<span style="color:var(--ps-warning)"><i class="bi bi-exclamation-triangle"></i> No models installed</span>';
                    });
                    return;
                }

                selects.forEach(function(sel) {
                    var currentVal = sel.value;
                    sel.innerHTML = "";

                    // Vision models group
                    var visionModels = models.filter(function(m) { return m.vision; });
                    var otherModels = models.filter(function(m) { return !m.vision; });

                    if (visionModels.length > 0) {
                        var vGroup = document.createElement("optgroup");
                        vGroup.label = "Vision models (recommended)";
                        visionModels.forEach(function(m) {
                            var opt = document.createElement("option");
                            opt.value = m.name;
                            opt.textContent = m.name + " (" + m.size_gb + " GB)";
                            vGroup.appendChild(opt);
                        });
                        sel.appendChild(vGroup);
                    }

                    if (otherModels.length > 0) {
                        var oGroup = document.createElement("optgroup");
                        oGroup.label = "Other models";
                        otherModels.forEach(function(m) {
                            var opt = document.createElement("option");
                            opt.value = m.name;
                            opt.textContent = m.name + " (" + m.size_gb + " GB)";
                            oGroup.appendChild(opt);
                        });
                        sel.appendChild(oGroup);
                    }

                    // Restore previous value if it exists, otherwise use server default
                    var found = false;
                    for (var i = 0; i < sel.options.length; i++) {
                        if (sel.options[i].value === currentVal) {
                            sel.value = currentVal;
                            found = true;
                            break;
                        }
                    }
                    if (!found && data.default) {
                        sel.value = data.default;
                    }
                });

                var vCount = models.filter(function(m) { return m.vision; }).length;
                var summary = models.length + " model" + (models.length !== 1 ? "s" : "");
                if (vCount > 0) {
                    summary += " (" + vCount + " vision)";
                }
                statuses.forEach(function(s) {
                    s.innerHTML = '<span style="color:var(--ps-success)"><i class="bi bi-check-circle"></i> ' + summary + '</span>';
                });
            })
            .catch(function(err) {
                statuses.forEach(function(s) {
                    s.innerHTML = '<span style="color:var(--ps-danger)"><i class="bi bi-x-circle"></i> Failed to load models</span>';
                });
                ollamaModelsFetched = false;
            });
    }

    // Fetch models when an Ollama-based step is clicked
    document.querySelectorAll('.sidebar-step[data-step="desc"], .sidebar-step[data-step="kw"], .sidebar-step[data-step="hl"], .sidebar-step[data-step="mcon"]').forEach(function(el) {
        el.addEventListener("click", function() {
            fetchOllamaModels();
        });
    });

    // ---- Prompt management ----

    var promptCache = {};  // workflow -> [{id, text, source}, ...]

    function _workflowPrefix(workflow) {
        if (workflow === "description") return "desc";
        if (workflow === "keywords") return "kw";
        if (workflow === "headline") return "hl";
        if (workflow === "consistency") return "mcon";
        if (workflow === "ai_search") return "ais";
        return workflow;
    }

    function fetchPrompts(workflow) {
        if (promptCache[workflow]) {
            populatePromptSelect(workflow, promptCache[workflow]);
            return;
        }
        fetch("/api/prompts/" + encodeURIComponent(workflow))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) return;
                promptCache[workflow] = data.prompts || [];
                populatePromptSelect(workflow, promptCache[workflow]);
            })
            .catch(function() {});
    }

    function populatePromptSelect(workflow, prompts) {
        var prefix = _workflowPrefix(workflow);
        var sel = document.getElementById(prefix + "-prompt-select");
        if (!sel) return;

        var currentVal = sel.value;
        sel.innerHTML = "";

        prompts.forEach(function(p) {
            var opt = document.createElement("option");
            opt.value = String(p.id);
            var label = p.id + " — " + p.text.substring(0, 80);
            if (p.text.length > 80) label += "...";
            if (p.source === "built-in") label += " (built-in)";
            opt.textContent = label;
            sel.appendChild(opt);
        });

        // Restore selection
        var found = false;
        for (var i = 0; i < sel.options.length; i++) {
            if (sel.options[i].value === currentVal) {
                sel.value = currentVal;
                found = true;
                break;
            }
        }
        if (!found && sel.options.length > 0) {
            // Default to first file prompt (id=1) or first available
            var filePrompt = prompts.find(function(p) { return p.source === "file"; });
            sel.value = filePrompt ? String(filePrompt.id) : String(prompts[0].id);
        }

        // Show the selected prompt text
        updatePromptText(workflow);
    }

    function updatePromptText(workflow) {
        var prefix = _workflowPrefix(workflow);
        var sel = document.getElementById(prefix + "-prompt-select");
        var textarea = document.getElementById(prefix + "-prompt-text");
        if (!sel || !textarea) return;

        var prompts = promptCache[workflow] || [];
        var selectedId = sel.value;
        var prompt = prompts.find(function(p) { return String(p.id) === selectedId; });
        textarea.value = prompt ? prompt.text : "";
        textarea.readOnly = true;

        // Reset edit state
        var editBtn = document.getElementById(prefix + "-prompt-edit");
        var saveBtn = document.getElementById(prefix + "-prompt-save");
        var status = document.getElementById(prefix + "-prompt-status");
        if (editBtn) { editBtn.style.display = ""; editBtn.textContent = ""; editBtn.innerHTML = '<i class="bi bi-pencil"></i> Edit'; }
        if (saveBtn) saveBtn.style.display = "none";
        if (status) status.innerHTML = "";
    }

    // Wire up prompt select change events
    document.querySelectorAll(".prompt-select").forEach(function(sel) {
        sel.addEventListener("change", function() {
            updatePromptText(sel.dataset.workflow);
        });
    });

    // Wire up Edit buttons
    document.querySelectorAll(".prompt-edit-btn").forEach(function(btn) {
        btn.addEventListener("click", function() {
            var wf = btn.dataset.workflow;
            var prefix = _workflowPrefix(wf);
            var textarea = document.getElementById(prefix + "-prompt-text");
            var saveBtn = document.getElementById(prefix + "-prompt-save");
            var sel = document.getElementById(prefix + "-prompt-select");

            if (textarea.readOnly) {
                // Enter edit mode
                textarea.readOnly = false;
                textarea.focus();
                textarea.style.borderColor = "var(--ps-accent)";
                btn.innerHTML = '<i class="bi bi-x-circle"></i> Cancel';
                if (saveBtn && sel.value !== "0") saveBtn.style.display = "";
            } else {
                // Cancel edit — restore original text
                textarea.readOnly = true;
                textarea.style.borderColor = "";
                updatePromptText(wf);
            }
        });
    });

    // Wire up Save buttons
    document.querySelectorAll(".prompt-save-btn").forEach(function(btn) {
        btn.addEventListener("click", function() {
            var wf = btn.dataset.workflow;
            var prefix = _workflowPrefix(wf);
            var textarea = document.getElementById(prefix + "-prompt-text");
            var sel = document.getElementById(prefix + "-prompt-select");
            var status = document.getElementById(prefix + "-prompt-status");
            var promptId = sel.value;
            var promptText = textarea.value.trim();

            if (!promptText) {
                if (status) status.innerHTML = '<span style="color:var(--ps-danger)">Prompt text cannot be empty</span>';
                return;
            }
            if (promptId === "0") {
                if (status) status.innerHTML = '<span style="color:var(--ps-danger)">Cannot overwrite built-in prompt</span>';
                return;
            }

            if (status) status.innerHTML = '<span class="text-muted">Saving...</span>';

            fetch("/api/prompts/" + encodeURIComponent(wf) + "/save", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({id: parseInt(promptId), text: promptText})
            })
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) {
                    if (status) status.innerHTML = '<span style="color:var(--ps-danger)">' + data.error + '</span>';
                    return;
                }
                if (status) status.innerHTML = '<span style="color:var(--ps-success)"><i class="bi bi-check-circle"></i> Saved</span>';
                // Update cache and UI
                textarea.readOnly = true;
                textarea.style.borderColor = "";
                btn.style.display = "none";
                var editBtn = document.getElementById(prefix + "-prompt-edit");
                if (editBtn) editBtn.innerHTML = '<i class="bi bi-pencil"></i> Edit';
                // Refresh prompts from server
                delete promptCache[wf];
                fetchPrompts(wf);
                // Clear status after 3s
                setTimeout(function() { if (status) status.innerHTML = ""; }, 3000);
            })
            .catch(function() {
                if (status) status.innerHTML = '<span style="color:var(--ps-danger)">Save failed</span>';
            });
        });
    });

    // Fetch prompts when annotate steps are clicked
    document.querySelectorAll('.sidebar-step[data-step="desc"]').forEach(function(el) {
        el.addEventListener("click", function() { fetchPrompts("description"); });
    });
    document.querySelectorAll('.sidebar-step[data-step="kw"]').forEach(function(el) {
        el.addEventListener("click", function() { fetchPrompts("keywords"); });
    });
    document.querySelectorAll('.sidebar-step[data-step="hl"]').forEach(function(el) {
        el.addEventListener("click", function() { fetchPrompts("headline"); });
    });
    document.querySelectorAll('.sidebar-step[data-step="mcon"]').forEach(function(el) {
        el.addEventListener("click", function() { fetchPrompts("consistency"); });
    });

    // ---- Collect form data ----

    function collectFormData() {
        var data = {};
        // Collect from both the sidebar form AND the inspector panel,
        // since step config panels are moved into the inspector (outside the form)
        var containers = [form, document.getElementById("inspector-content"),
                          document.getElementById("ps-folder-menu")];
        containers.forEach(function(container) {
            if (!container) return;
            container.querySelectorAll("input[type=text], input[type=number], input[type=hidden], select").forEach(function(el) {
                if (el.name) data[el.name] = el.value.trim();
            });
            container.querySelectorAll("input[type=checkbox]").forEach(function(el) {
                if (el.name) data[el.name] = el.checked;
            });
        });
        // Also collect from any step-config panels still in the form
        // (panels that haven't been clicked/moved to inspector yet)
        document.querySelectorAll(".step-config input[type=text], .step-config input[type=number], .step-config input[type=hidden], .step-config select").forEach(function(el) {
            if (el.name && !(el.name in data)) data[el.name] = el.value.trim();
        });
        document.querySelectorAll(".step-config input[type=checkbox]").forEach(function(el) {
            if (el.name && !(el.name in data)) data[el.name] = el.checked;
        });
        // Include the user's selection order so backend runs steps in this sequence
        data.step_order = selectionOrder.slice();
        return data;
    }

    // ---- Validate Workflow button ----

    btnValidateWf.addEventListener("click", function() {
        var path = photoDirInput.value.trim();

        // If folder not yet validated, do that first then show results
        if (path && !folderValid) {
            fetch("/api/validate_folder?path=" + encodeURIComponent(path))
                .then(function(res) { return res.json(); })
                .then(function(vdata) {
                    if (vdata.valid) {
                        folderValid = true;
                        photoDirInput.classList.remove("is-invalid");
                        photoDirInput.classList.add("is-valid");
                        if (vdata.warning) {
                            setFolderStatus(
                                '<i class="bi bi-exclamation-triangle-fill"></i> ' + vdata.warning,
                                "text-warning"
                            );
                        } else {
                            setFolderStatus(
                                '<i class="bi bi-check-circle-fill"></i> ' + vdata.photo_count + ' photo file'
                                + (vdata.photo_count !== 1 ? 's' : '') + ' found',
                                "text-success"
                            );
                        }
                    } else {
                        photoDirInput.classList.add("is-invalid");
                        setFolderStatus(
                            '<i class="bi bi-x-circle-fill"></i> ' + vdata.reason,
                            "text-danger"
                        );
                    }
                    showValidationWithPreflight();
                })
                .catch(function() {
                    setFolderStatus(
                        '<i class="bi bi-x-circle-fill"></i> Validation request failed',
                        "text-danger"
                    );
                    showValidationWithPreflight();
                });
            return;
        }

        showValidationWithPreflight();
    });

    function showValidationWithPreflight(callback) {
        var v = validateWorkflow();
        var data = collectFormData();

        // Run preflight tool check and advisory checks in parallel
        var preflightDone = false;
        var advisoryDone = false;
        var advisories = [];

        function onBothDone() {
            if (!preflightDone || !advisoryDone) return;
            showValidationResult(v);
            showAdvisoryPanel(advisories);
            if (callback) callback(v);
        }

        // Preflight
        fetch("/api/preflight", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(data)
        })
        .then(function(res) { return res.json(); })
        .then(function(pf) {
            if (!pf.ok) {
                v.valid = false;
                for (var i = 0; i < pf.missing.length; i++) {
                    var m = pf.missing[i];
                    v.errors.push(
                        "Missing tool: " + m.label
                        + " (needed by: " + m.needed_by.join(", ") + ")"
                    );
                }
            }
            if (pf.ok && pf.tools && Object.keys(pf.tools).length > 0) {
                var toolNames = [];
                for (var t in pf.tools) {
                    toolNames.push(pf.tools[t].resolved);
                }
                v.toolsOk = toolNames;
            }
            preflightDone = true;
            onBothDone();
        })
        .catch(function() {
            v.warnings.push("Could not run tool preflight check.");
            preflightDone = true;
            onBothDone();
        });

        // Advisory checks (non-blocking, informational)
        fetch("/api/advisory", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(data)
        })
        .then(function(res) { return res.json(); })
        .then(function(result) {
            advisories = result;
            advisoryDone = true;
            onBothDone();
        })
        .catch(function() {
            advisoryDone = true;
            onBothDone();
        });
    }

    function showAdvisoryPanel(advisories) {
        if (!advisories || advisories.length === 0) {
            advisoryPanel.style.display = "none";
            advisoryPanel.innerHTML = "";
            return;
        }

        var html = '<div class="adv-header">'
            + '<i class="bi bi-clipboard-pulse"></i> '
            + advisories.length + ' advisory '
            + (advisories.length === 1 ? 'note' : 'notes')
            + '</div>';

        for (var i = 0; i < advisories.length; i++) {
            var adv = advisories[i];
            var cls = adv.level === "warning" ? "adv-warn" : "adv-info";
            html += '<div class="adv-item ' + cls + '">';
            html += '<i class="bi ' + adv.icon + '"></i> ';
            html += '<strong>' + adv.title + '</strong>';
            html += '<div class="adv-detail">' + adv.detail + '</div>';
            html += '</div>';
        }

        advisoryPanel.innerHTML = html;
        advisoryPanel.style.display = "block";
    }

    function showValidationResult(v) {
        var html = "";
        var cls = "vr-pass";

        if (v.errors.length > 0) {
            cls = "vr-fail";
            for (var i = 0; i < v.errors.length; i++) {
                html += '<div class="vr-item vr-error"><i class="bi bi-x-circle" style="font-size:.75rem"></i> ' + v.errors[i] + '</div>';
            }
        }

        if (v.warnings.length > 0) {
            if (cls !== "vr-fail") cls = "vr-fail";
            for (var j = 0; j < v.warnings.length; j++) {
                html += '<div class="vr-item vr-warning"><i class="bi bi-exclamation-triangle" style="font-size:.75rem"></i> ' + v.warnings[j] + '</div>';
            }
        }

        if (v.errors.length === 0 && v.warnings.length === 0) {
            var msg = "Workflow is valid. Folder, steps, and ordering all check out.";
            if (v.toolsOk && v.toolsOk.length > 0) {
                msg += " Tools verified: " + v.toolsOk.join(", ") + ".";
            }
            html = '<div class="vr-item vr-ok"><i class="bi bi-check-circle" style="font-size:.75rem"></i> ' + msg + '</div>';
        }

        validationResult.innerHTML = html;
        validationResult.className = "validation-result " + cls;
        validationResult.style.display = "block";

        // Auto-hide after 10 seconds if all good
        if (v.valid && v.warnings.length === 0) {
            setTimeout(function() {
                validationResult.style.display = "none";
            }, 10000);
        }
    }

    // ---- Run pipeline ----

    btnRun.addEventListener("click", function() {
        var data = collectFormData();

        // If folder hasn't been validated yet, do it first then re-check
        if (data.photo_dir && !folderValid) {
            fetch("/api/validate_folder?path=" + encodeURIComponent(data.photo_dir))
                .then(function(res) { return res.json(); })
                .then(function(vdata) {
                    if (vdata.valid) {
                        folderValid = true;
                        photoDirInput.classList.remove("is-invalid");
                        photoDirInput.classList.add("is-valid");
                        if (vdata.warning) {
                            setFolderStatus(
                                '<i class="bi bi-exclamation-triangle-fill"></i> ' + vdata.warning,
                                "text-warning"
                            );
                        } else {
                            setFolderStatus(
                                '<i class="bi bi-check-circle-fill"></i> ' + vdata.photo_count + ' photo file'
                                + (vdata.photo_count !== 1 ? 's' : '') + ' found',
                                "text-success"
                            );
                        }
                    } else {
                        photoDirInput.classList.add("is-invalid");
                        setFolderStatus(
                            '<i class="bi bi-x-circle-fill"></i> ' + vdata.reason,
                            "text-danger"
                        );
                    }
                    // Now run the full validation
                    runWithValidation();
                })
                .catch(function() {
                    setFolderStatus(
                        '<i class="bi bi-x-circle-fill"></i> Validation request failed',
                        "text-danger"
                    );
                });
            return;
        }

        runWithValidation();
    });

    function runWithValidation() {
        showValidationWithPreflight(function(v) {
            // Hard errors: block execution
            if (!v.valid) {
                showPreRunDialog(v.errors, [], false);
                return;
            }

            // Warnings: show confirmation
            if (v.warnings.length > 0) {
                showPreRunDialog([], v.warnings, true);
                return;
            }

            // All clear
            startPipeline(collectFormData());
        });
    }

    function showPreRunDialog(errors, warnings, allowProceed) {
        var lines = [];

        if (errors.length > 0) {
            lines.push("CANNOT RUN:");
            for (var i = 0; i < errors.length; i++) {
                lines.push("  - " + errors[i]);
            }
        }

        if (warnings.length > 0) {
            if (lines.length > 0) lines.push("");
            lines.push("WARNINGS:");
            for (var j = 0; j < warnings.length; j++) {
                lines.push("  - " + warnings[j]);
            }
        }

        if (allowProceed) {
            lines.push("");
            lines.push("Proceed anyway?");
            if (confirm(lines.join("\n"))) {
                startPipeline(collectFormData());
            }
        } else {
            alert(lines.join("\n"));
        }
    }

    // Track pipeline step labels for strip visualization
    var pipelineStepLabels = [];

    function startPipeline(data) {
        psEmit("ps:job-started", {kind: "run"});
        btnRun.disabled = true;
        btnCancel.style.display = "inline-flex";
        logPanel.classList.add("active");
        progressBar.classList.add("active");

        // Scroll log panel into view so it's immediately visible
        setTimeout(function() {
            logPanel.scrollIntoView({ behavior: "smooth", block: "center" });
        }, 100);

        // Reset log state
        logOffset = 0;
        logLineCount = 0;
        logAutoScroll = true;
        logPanel.innerHTML = "";

        // Show header with override notice if applicable
        var header = "Starting pipeline...\n";
        if (orderOverride) {
            header += "NOTE: Running with user-overridden step order.\n";
        }
        appendLogLines(header);

        // Project mode: only if the target folder has NO photos of its own
        // (i.e. it is a project root containing subfolders with photos)
        if (detectedSubfolders.length > 0 && detectedPhotoCount === 0) {
            data.project_folders = detectedSubfolders.map(function(f) { return f.path; });
            appendLogLines("Project mode: " + detectedSubfolders.length + " subfolders\n");
        }

        postJson("/api/run", data)
        .then(function(r) {
            var body = r.body || {};
            if (r.status === 409 && body.needs_confirm) {
                btnRun.disabled = false;
                btnCancel.style.display = "none";
                if (confirm("This folder can't store undo information (it may be read-only).\n\n" +
                            "Run anyway, without undo?")) {
                    data.no_undo = true;
                    startPipeline(data);
                }
                return;
            }
            if (body.error) {
                logPanel.innerHTML = "";
                appendLogLines("Error: " + body.error + "\n");
                btnRun.disabled = false;
                btnCancel.style.display = "none";
                if (r.status === 409 && body.busy) showBusyToast(body);
                return;
            }
            currentJobId = body.job_id;
            pipelineStepLabels = body.steps || [];
            renderStepBadges(body.steps);
            // Initialize pipeline strip
            if (pipelineStepLabels.length > 0) {
                updatePipelineStrip(pipelineStepLabels, 0, "running");
            }
            startPolling();
            setRunsOpen(true);
        })
        .catch(function(err) {
            logPanel.innerHTML = "";
            appendLogLines("Request failed: " + err + "\n");
            btnRun.disabled = false;
            btnCancel.style.display = "none";
        });
    }

    // Follow a job that is already running (an undo, or a run found after a reload)
    function attachToJob(jobId, labels, header, quiet) {
        if (!quiet) psEmit("ps:job-started", {jobId: jobId});
        if (pollTimer) clearInterval(pollTimer);
        btnRun.disabled = true;
        btnCancel.style.display = "inline-flex";
        logPanel.classList.add("active");
        progressBar.classList.add("active");
        logOffset = 0;
        logLineCount = 0;
        logAutoScroll = true;
        logPanel.innerHTML = "";
        if (header) appendLogLines(header);
        currentJobId = jobId;
        pipelineStepLabels = labels || [];
        renderStepBadges(pipelineStepLabels);
        if (pipelineStepLabels.length > 0) updatePipelineStrip(pipelineStepLabels, 0, "running");
        startPolling();
        if (!quiet) setRunsOpen(true);
    }

    // ---- Cancel ----

    btnCancel.addEventListener("click", function() {
        if (!currentJobId) return;
        fetch("/api/cancel/" + currentJobId, {method: "POST"});
    });

    // ---- Polling ----

    function startPolling() {
        pollTimer = setInterval(function() {
            if (!currentJobId) return;
            fetch("/api/log/" + currentJobId + "?since=" + logOffset)
                .then(function(res) { return res.json(); })
                .then(function(data) {
                    // logOffset counts log lines already shown (the server's "next")
                    if (data.lines && data.lines.length) {
                        appendLogLines(data.lines.join("\n") + "\n");
                    }
                    if (typeof data.next === "number") logOffset = data.next;

                    // Update step badges with status info
                    updateStepBadges({
                        status: data.status,
                        current_step: data.current_step,
                        warning_steps: data.warning_steps,
                    });

                    // Update pipeline strip
                    if (pipelineStepLabels.length > 0) {
                        updatePipelineStrip(pipelineStepLabels, data.current_step || 0, data.status,
                                            data.warning_steps, data.progress);
                    }

                    if (data.status !== "running") {
                        var finishedJobId = currentJobId;
                        if (finishedJobId) finishedJobIds[finishedJobId] = true;
                        psEmit("ps:job-finished", {jobId: finishedJobId, status: data.status,
                                                   warnings: !!data.warnings,
                                                   preview: !!finishedJobId && finishedJobId === previewJobId});
                        clearInterval(pollTimer);
                        btnRun.disabled = false;
                        btnCancel.style.display = "none";
                        currentJobId = null;
                        if (finishedJobId && finishedJobId === previewJobId) {
                            if (data.status === "done") loadPreview(finishedJobId);
                            return;
                        }
                        // Play completion sound
                        // Steps with per-file failures get the attention tone, not the chime
                        if (data.status === "done" && !data.warnings) playSuccessSound();
                        else playErrorSound();
                        // Refresh what the run may have changed: blur results,
                        // compliance, metadata, the grid, and the run history
                        if (lastResolvedPath) {
                            checkBlurResultsAvailable(lastResolvedPath);
                            fetchStockComplianceResults(lastResolvedPath);
                            fetchFolderMetaStats(lastResolvedPath);
                            fetchPhotoThumbs(lastResolvedPath, 1);
                            refreshRuns();
                        }
                    }
                })
                .catch(function() { /* ignore transient errors */ });
        }, 1000);
    }

    // ---- Log formatting ----

    function appendLogLines(text) {
        if (!text) return;
        var lines = text.split("\n");
        // If text ends with newline, remove trailing empty string
        if (lines.length > 0 && lines[lines.length - 1] === "") {
            lines.pop();
        }
        var frag = document.createDocumentFragment();
        for (var i = 0; i < lines.length; i++) {
            logLineCount++;
            var line = lines[i];
            var div = document.createElement("div");
            div.className = "log-line";

            // Detect step headers
            if (/^\[Step \d+\]/.test(line) || /^={10,}$/.test(line)) {
                div.className += " log-step-header";
            }

            var numSpan = document.createElement("span");
            numSpan.className = "log-line-num";
            numSpan.textContent = logLineCount;

            var textSpan = document.createElement("span");
            textSpan.className = "log-line-text";
            textSpan.textContent = line;

            div.appendChild(numSpan);
            div.appendChild(textSpan);
            frag.appendChild(div);
        }

        // Remove scroll lock indicator if present before appending
        var lockEl = logPanel.querySelector(".log-scroll-lock");
        if (lockEl) lockEl.remove();

        logPanel.appendChild(frag);

        // Re-add scroll lock indicator if not auto-scrolling
        if (!logAutoScroll) {
            showScrollLockIndicator();
        }

        if (logAutoScroll) {
            logPanel.scrollTop = logPanel.scrollHeight;
        }
    }

    function showScrollLockIndicator() {
        if (logPanel.querySelector(".log-scroll-lock")) return;
        var lockDiv = document.createElement("div");
        lockDiv.className = "log-scroll-lock";
        var badge = document.createElement("span");
        badge.className = "log-scroll-lock-badge";
        badge.textContent = "\u2193 Scroll locked \u2014 click to resume";
        badge.addEventListener("click", function() {
            logAutoScroll = true;
            logPanel.scrollTop = logPanel.scrollHeight;
            lockDiv.remove();
        });
        lockDiv.appendChild(badge);
        logPanel.appendChild(lockDiv);
    }

    // Detect user scrolling up in log panel
    logPanel.addEventListener("scroll", function() {
        var atBottom = logPanel.scrollHeight - logPanel.scrollTop - logPanel.clientHeight < 30;
        logAutoScroll = atBottom;
        if (atBottom) {
            var lockEl = logPanel.querySelector(".log-scroll-lock");
            if (lockEl) lockEl.remove();
        }
    });

    // ---- Step badges ----

    function renderStepBadges(steps) {
        stepsContainer.innerHTML = "";
        steps.forEach(function(label, i) {
            var span = document.createElement("span");
            span.className = "pipeline-step";
            span.textContent = label;
            span.dataset.index = i;
            stepsContainer.appendChild(span);
        });
    }

    function updateStepBadges(data) {
        var badges = stepsContainer.querySelectorAll(".pipeline-step");
        var warned = data.warning_steps || [];
        badges.forEach(function(badge, i) {
            badge.classList.remove("running", "done", "failed", "warning");
            if (warned.indexOf(i) >= 0 && (data.status !== "running" || i < data.current_step)) {
                badge.classList.add("warning");
            } else if (data.status === "done") {
                badge.classList.add("done");
            } else if (data.status === "failed" || data.status === "cancelled") {
                if (i < data.current_step)       badge.classList.add("done");
                else if (i === data.current_step) badge.classList.add("failed");
            } else {
                if (i < data.current_step)       badge.classList.add("done");
                else if (i === data.current_step) badge.classList.add("running");
            }
        });
    }

    // ---- Standalone Search EXIF / IPTC ----

    var btnSearch       = document.getElementById("btn-search");
    var btnSearchCancel = document.getElementById("btn-search-cancel");
    var searchLog       = document.getElementById("search-log");
    var searchDirInput  = document.getElementById("search-dir");
    var searchQueryInput = document.getElementById("search-query");
    var searchJobId     = null;
    var searchPollTimer = null;

    // Wire up the docs link in the search panel
    var searchDocsLink = document.querySelector(".search-docs-link");
    if (searchDocsLink) {
        searchDocsLink.addEventListener("click", function(e) {
            e.stopPropagation();
            openDocsModal(searchDocsLink.dataset.doc);
        });
    }

    var _textSearchStartTime = 0;
    var _textSearchTimer = null;

    function launchTextSearch() {
        var dir = searchDirInput.value.trim() || photoDirInput.value.trim();
        var query = searchQueryInput.value.trim();

        if (!dir) {
            alert("Please specify a directory to search in.");
            return;
        }
        if (!query) {
            alert("Please enter a search query.");
            return;
        }

        var payload = {
            photo_dir: dir,
            search_query: query,
            search_fields: document.getElementById("search-fields").value,
            search_media_types: document.getElementById("search-media-types").value,
            search_recursive: document.getElementById("search-recursive").checked,
            search_fzf: document.getElementById("search-fzf").checked,
            search_copy_to: document.getElementById("search-copy-to").value.trim()
        };

        btnSearch.disabled = true;
        btnSearchCancel.style.display = "inline-block";
        textSearchResultsEl.style.display = "none";
        textSearchResultsEl.innerHTML = "";
        searchLog.style.display = "block";
        searchLog.classList.add("active");
        searchLog.textContent = "Searching in " + dir + " ...\n";

        _textSearchStartTime = Date.now();
        clearInterval(_textSearchTimer);
        _textSearchTimer = setInterval(function() {
            var secs = ((Date.now() - _textSearchStartTime) / 1000).toFixed(0);
            btnSearch.textContent = "Searching... (" + secs + "s)";
        }, 1000);
        btnSearch.innerHTML = '<i class="bi bi-arrow-repeat" style="animation:spin 1s linear infinite"></i> Searching... (0s)';

        fetch("/api/search", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(payload)
        })
        .then(function(res) { return res.json(); })
        .then(function(body) {
            if (body.error) {
                searchLog.textContent = "Error: " + body.error;
                btnSearch.disabled = false;
                btnSearch.innerHTML = '<i class="bi bi-search"></i> Search';
                clearInterval(_textSearchTimer);
                btnSearchCancel.style.display = "none";
                return;
            }
            searchJobId = body.job_id;
            startSearchPolling();
        })
        .catch(function(err) {
            searchLog.textContent = "Request failed: " + err;
            btnSearch.disabled = false;
            btnSearch.innerHTML = '<i class="bi bi-search"></i> Search';
            clearInterval(_textSearchTimer);
            btnSearchCancel.style.display = "none";
        });
    }

    btnSearch.addEventListener("click", launchTextSearch);

    searchQueryInput.addEventListener("keydown", function(e) {
        if (e.key === "Enter") {
            e.preventDefault();
            launchTextSearch();
        }
    });

    btnSearchCancel.addEventListener("click", function() {
        if (!searchJobId) return;
        fetch("/api/cancel/" + searchJobId, {method: "POST"});
    });

    var searchResultsEl = document.getElementById("search-results");
    var textSearchResultsEl = document.getElementById("text-search-results");

    function startSearchPolling() {
        searchPollTimer = setInterval(function() {
            if (!searchJobId) return;
            fetch("/api/status/" + searchJobId)
                .then(function(res) { return res.json(); })
                .then(function(data) {
                    searchLog.textContent = data.log;
                    searchLog.scrollTop = searchLog.scrollHeight;
                    if (data.status !== "running") {
                        var finishedSearchId = searchJobId;
                        clearInterval(searchPollTimer);
                        clearInterval(_textSearchTimer);
                        btnSearch.disabled = false;
                        btnSearch.innerHTML = '<i class="bi bi-search"></i> Search';
                        btnSearchCancel.style.display = "none";
                        searchJobId = null;
                        // Parse matched files from the whole log (status only carries
                        // the last lines) and fetch thumbnails
                        if (data.status === "done") {
                            fetch("/api/log/" + finishedSearchId + "?since=0")
                                .then(function(res) { return res.json(); })
                                .then(function(full) { renderSearchResults((full.lines || []).join("\n")); })
                                .catch(function() { renderSearchResults(data.log); });
                        }
                    }
                })
                .catch(function() { /* ignore transient errors */ });
        }, 1000);
    }

    function renderSearchResults(log) {
        // Extract the resolved search directory from the log header
        // (the server normalizes it, e.g. C:\... -> /mnt/c/... on WSL)
        var dirMatch = log.match(/^Search directory:\s*(.+)$/m);
        var searchDir = dirMatch ? dirMatch[1].trim() : (searchDirInput.value.trim() || photoDirInput.value.trim());

        // Extract file paths from search output lines like "File: ./relative/path.jpg"
        var fileRegex = /^File:\s*(.+)$/gm;
        var match;
        var files = [];
        while ((match = fileRegex.exec(log)) !== null) {
            var f = match[1].trim();
            if (!f) continue;
            // Convert relative paths to absolute by prepending the resolved search dir
            if (f.startsWith("./")) {
                f = searchDir + "/" + f.substring(2);
            } else if (!f.startsWith("/") && !f.match(/^[A-Za-z]:/)) {
                f = searchDir + "/" + f;
            }
            files.push(f);
        }

        if (files.length === 0) {
            textSearchResultsEl.style.display = "none";
            return;
        }

        // Show loading state
        textSearchResultsEl.style.display = "block";
        textSearchResultsEl.innerHTML = '<div class="search-results-header">'
            + '<span><i class="bi bi-images"></i> ' + files.length + ' match' + (files.length !== 1 ? 'es' : '') + ' found</span>'
            + '<span class="text-muted">Loading metadata...</span></div>';

        // Fetch metadata for matched files
        fetch("/api/search_meta", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({files: files})
        })
        .then(function(res) { return res.json(); })
        .then(function(data) {
            var results = data.results || [];
            var html = '<div class="search-results-header">'
                + '<span><i class="bi bi-images"></i> ' + results.length + ' match' + (results.length !== 1 ? 'es' : '') + '</span></div>';

            // Build a lookup by file path for metadata
            var metaMap = {};
            results.forEach(function(r) { metaMap[r.file] = r; });

            // Store metadata for modal use
            window._searchMetaMap = metaMap;
            window._searchFiles = files;

            // Render grid — use original file order
            html += '<div class="search-results-grid">';
            files.forEach(function(filepath, idx) {
                var m = metaMap[filepath] || {filename: filepath.split("/").pop(), comment: "", caption: "", keywords: ""};
                var thumbUrl = "/api/thumbnail?path=" + encodeURIComponent(filepath) + "&size=200";

                html += '<div class="search-result-card">';
                html += '<a href="#" class="photo-preview-link" data-idx="' + idx + '">';
                html += '<img src="' + thumbUrl + '" alt="' + escapeHtml(m.filename) + '" loading="lazy">';
                html += '</a>';
                html += '<div class="search-result-meta">';
                html += '<div class="search-result-filename" title="' + escapeHtml(filepath) + '">' + escapeHtml(m.filename) + '</div>';
                if (m.caption) {
                    html += '<div class="search-result-field"><span class="search-result-field-label">Caption:</span> ' + escapeHtml(m.caption) + '</div>';
                }
                if (m.comment) {
                    html += '<div class="search-result-field"><span class="search-result-field-label">Comment:</span> ' + escapeHtml(m.comment) + '</div>';
                }
                if (m.keywords) {
                    html += '<div class="search-result-field"><span class="search-result-field-label">Keywords:</span> ' + escapeHtml(m.keywords) + '</div>';
                }
                html += '</div></div>';
            });
            html += '</div>';

            textSearchResultsEl.innerHTML = html;
            wireTextSearchPreviewLinks();
        })
        .catch(function() {
            // Fallback: show thumbnails without metadata
            window._searchMetaMap = {};
            window._searchFiles = files;
            var html = '<div class="search-results-header">'
                + '<span><i class="bi bi-images"></i> ' + files.length + ' matches</span></div>';
            html += '<div class="search-results-grid">';
            files.forEach(function(filepath, idx) {
                var fname = filepath.split("/").pop();
                var thumbUrl = "/api/thumbnail?path=" + encodeURIComponent(filepath) + "&size=200";
                html += '<div class="search-result-card">';
                html += '<a href="#" class="photo-preview-link" data-idx="' + idx + '"><img src="' + thumbUrl + '" alt="' + escapeHtml(fname) + '" loading="lazy"></a>';
                html += '<div class="search-result-meta"><div class="search-result-filename">' + escapeHtml(fname) + '</div></div>';
                html += '</div>';
            });
            html += '</div>';
            textSearchResultsEl.innerHTML = html;
            wireTextSearchPreviewLinks();
        });
    }

    // ---- Structured Search ----

    var btnDiscoverFields      = document.getElementById("btn-discover-fields");
    var discoverStatus         = document.getElementById("discover-status");
    var structuredFieldsEl     = document.getElementById("structured-fields");
    var exifFilterList         = document.getElementById("exif-filter-list");
    var iptcFilterList         = document.getElementById("iptc-filter-list");
    var addFieldSelect         = document.getElementById("add-field-select");
    var btnStructuredSearch    = document.getElementById("btn-structured-search");
    var structuredSearchStatus = document.getElementById("structured-search-status");
    var structuredResultsHeader = document.getElementById("structured-results-header");

    // Full schema stored after discover
    var _discoveredSchema = null;

    // Track active filter field names to avoid duplicates
    var _activeFilters = {};

    if (btnDiscoverFields) {
        btnDiscoverFields.addEventListener("click", function() {
            discoverFields();
        });
    }

    if (btnStructuredSearch) {
        btnStructuredSearch.addEventListener("click", function() {
            runStructuredSearch();
        });
    }

    // Enter key in any structured search input triggers search
    var structuredFieldsEl = document.getElementById("structured-fields");
    if (structuredFieldsEl) {
        structuredFieldsEl.addEventListener("keydown", function(e) {
            if (e.key === "Enter") {
                e.preventDefault();
                runStructuredSearch();
            }
        });
    }

    if (addFieldSelect) {
        addFieldSelect.addEventListener("change", function() {
            var val = addFieldSelect.value;
            if (!val || !_discoveredSchema) return;

            // Find the field in the schema
            var allFields = (_discoveredSchema.exif_fields || []).concat(_discoveredSchema.iptc_fields || []);
            var field = null;
            var group = null;
            for (var i = 0; i < allFields.length; i++) {
                if (allFields[i].name === val) {
                    field = allFields[i];
                    // Determine group
                    var isIptc = false;
                    for (var j = 0; j < (_discoveredSchema.iptc_fields || []).length; j++) {
                        if (_discoveredSchema.iptc_fields[j].name === val) { isIptc = true; break; }
                    }
                    group = isIptc ? "IPTC" : "EXIF";
                    break;
                }
            }

            if (field) {
                var targetList = group === "IPTC" ? iptcFilterList : exifFilterList;
                var row = renderFilterRow(field, group);
                targetList.appendChild(row);
                _activeFilters[val] = true;
                refreshAddFieldDropdown();
            }

            addFieldSelect.value = "";
        });
    }

    function discoverFields() {
        var dir = searchDirInput.value.trim() || photoDirInput.value.trim();
        if (!dir) {
            discoverStatus.innerHTML = '<span style="color:var(--ps-danger)">Please specify a directory first.</span>';
            return;
        }

        var recursive = document.getElementById("search-recursive").checked;
        btnDiscoverFields.disabled = true;

        // Show progress indicator with elapsed timer
        var startTime = Date.now();
        var progressTimer = null;
        function updateProgress(msg) {
            var elapsed = ((Date.now() - startTime) / 1000).toFixed(0);
            discoverStatus.innerHTML = '<span class="text-muted">'
                + '<i class="bi bi-arrow-repeat" style="animation:spin 1s linear infinite"></i> '
                + msg + ' (' + elapsed + 's)</span>';
        }

        // Single-phase discovery — the endpoint handles counting, auto-recursion, and sampling
        var scanMsg = recursive ? "Scanning folder tree for photos..." : "Scanning folder for photos...";
        updateProgress(scanMsg);
        progressTimer = setInterval(function() { updateProgress(scanMsg); }, 1000);

        var url = "/api/search/discover?path=" + encodeURIComponent(dir)
                + "&recursive=" + (recursive ? "1" : "0");
        fetch(url)
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (progressTimer) clearInterval(progressTimer);
                btnDiscoverFields.disabled = false;

                if (data.error) {
                    discoverStatus.innerHTML = '<span style="color:var(--ps-danger)"><i class="bi bi-x-circle"></i> ' + escapeHtml(data.error) + '</span>';
                    return;
                }

                _discoveredSchema = data;

                // Clear existing filter rows
                exifFilterList.innerHTML = "";
                iptcFilterList.innerHTML = "";
                _activeFilters = {};

                // Populate default fields
                var defaultFields = data.default_fields || [];
                var allExif = data.exif_fields || [];
                var allIptc = data.iptc_fields || [];

                defaultFields.forEach(function(dfName) {
                    // Find in EXIF first, then IPTC
                    var field = null;
                    var group = "EXIF";
                    for (var i = 0; i < allExif.length; i++) {
                        if (allExif[i].name === dfName) { field = allExif[i]; break; }
                    }
                    if (!field) {
                        for (var j = 0; j < allIptc.length; j++) {
                            if (allIptc[j].name === dfName) { field = allIptc[j]; group = "IPTC"; break; }
                        }
                    }
                    if (field) {
                        var targetList = group === "IPTC" ? iptcFilterList : exifFilterList;
                        var row = renderFilterRow(field, group);
                        targetList.appendChild(row);
                        _activeFilters[dfName] = true;
                    }
                });

                // Show the structured fields area
                structuredFieldsEl.style.display = "block";

                // Populate add-field dropdown
                refreshAddFieldDropdown();

                var elapsed = ((Date.now() - startTime) / 1000).toFixed(1);
                var statusMsg = '<span style="color:var(--ps-success)"><i class="bi bi-check-circle"></i> '
                    + 'Sampled ' + (data.sampled || 0) + ' of ' + (data.total || 0) + ' files'
                    + ' in ' + elapsed + 's';
                if (data.auto_recursive) {
                    statusMsg += '</span> <span style="color:var(--ps-warning)"><i class="bi bi-exclamation-triangle"></i> '
                        + 'No photos in top folder — scanned subfolders';
                    // Auto-check the recursive checkbox so the search also recurses
                    var recCheckbox = document.getElementById("search-recursive");
                    if (recCheckbox && !recCheckbox.checked) recCheckbox.checked = true;
                }
                statusMsg += '</span>';
                discoverStatus.innerHTML = statusMsg;
            })
            .catch(function(err) {
                if (progressTimer) clearInterval(progressTimer);
                btnDiscoverFields.disabled = false;
                discoverStatus.innerHTML = '<span style="color:var(--ps-danger)"><i class="bi bi-x-circle"></i> ' + escapeHtml(String(err)) + '</span>';
            });
    }

    function renderFilterRow(field, group) {
        var filterMode = field.filter_mode || "";  // "regex", "keywords_all", "select", or ""
        var row = document.createElement("div");
        row.className = "structured-filter-row";
        row.dataset.fieldName = field.field || field.name;  // column name for catalog, exiftool name for structured
        row.dataset.fieldGroup = group;
        row.dataset.fieldType = field.type;
        row.dataset.filterMode = filterMode;

        var nameSpan = document.createElement("span");
        nameSpan.className = "filter-name";
        nameSpan.textContent = field.name;
        row.appendChild(nameSpan);

        var inputsDiv = document.createElement("div");
        inputsDiv.className = "filter-inputs";

        // Special filter modes override the default type-based rendering
        if (filterMode === "regex") {
            var regexInput = document.createElement("input");
            regexInput.type = "text";
            regexInput.className = "form-control form-control-sm";
            regexInput.placeholder = "regex pattern (e.g. IMG_\\d{4})";
            regexInput.dataset.role = "value";
            regexInput.style.maxWidth = "300px";
            inputsDiv.appendChild(regexInput);
            var regexHint = document.createElement("span");
            regexHint.className = "range-sep";
            regexHint.textContent = "regex";
            regexHint.style.fontSize = "9px";
            regexHint.style.opacity = "0.6";
            inputsDiv.appendChild(regexHint);

        } else if (filterMode === "keywords_all") {
            var kwInput = document.createElement("input");
            kwInput.type = "text";
            kwInput.className = "form-control form-control-sm";
            kwInput.placeholder = "space-separated terms (all must match)";
            kwInput.dataset.role = "value";
            kwInput.style.maxWidth = "300px";
            inputsDiv.appendChild(kwInput);
            var kwHint = document.createElement("span");
            kwHint.className = "range-sep";
            kwHint.textContent = "all match, regex";
            kwHint.style.fontSize = "9px";
            kwHint.style.opacity = "0.6";
            inputsDiv.appendChild(kwHint);

        } else if (field.type === "numeric") {
            var minInput = document.createElement("input");
            minInput.type = "number";
            minInput.className = "form-control form-control-sm";
            minInput.placeholder = field.min != null ? String(field.min) : "min";
            minInput.dataset.role = "min";
            if (field.min != null) minInput.title = "Min observed: " + field.min;
            inputsDiv.appendChild(minInput);

            var sep = document.createElement("span");
            sep.className = "range-sep";
            sep.textContent = "\u2014";
            inputsDiv.appendChild(sep);

            var maxInput = document.createElement("input");
            maxInput.type = "number";
            maxInput.className = "form-control form-control-sm";
            maxInput.placeholder = field.max != null ? String(field.max) : "max";
            maxInput.dataset.role = "max";
            if (field.max != null) maxInput.title = "Max observed: " + field.max;
            inputsDiv.appendChild(maxInput);

        } else if (field.type === "date") {
            var minDate = document.createElement("input");
            minDate.type = "date";
            minDate.className = "form-control form-control-sm";
            minDate.dataset.role = "min";
            if (field.min) minDate.title = "Earliest: " + field.min;
            inputsDiv.appendChild(minDate);

            var dateSep = document.createElement("span");
            dateSep.className = "range-sep";
            dateSep.textContent = "\u2014";
            inputsDiv.appendChild(dateSep);

            var maxDate = document.createElement("input");
            maxDate.type = "date";
            maxDate.className = "form-control form-control-sm";
            maxDate.dataset.role = "max";
            if (field.max) maxDate.title = "Latest: " + field.max;
            inputsDiv.appendChild(maxDate);

        } else if (field.type === "select" && field.values && field.values.length > 0) {
            var cbGroup = document.createElement("div");
            cbGroup.className = "filter-checkbox-group";
            cbGroup.dataset.role = "values";
            field.values.forEach(function(v) {
                var lbl = document.createElement("label");
                lbl.className = "filter-checkbox-item";
                var cb = document.createElement("input");
                cb.type = "checkbox";
                cb.value = v;
                cb.className = "form-check-input";
                lbl.appendChild(cb);
                lbl.appendChild(document.createTextNode(" " + v));
                cbGroup.appendChild(lbl);
            });
            inputsDiv.appendChild(cbGroup);

        } else {
            // text type
            var textInput = document.createElement("input");
            textInput.type = "text";
            textInput.className = "form-control form-control-sm";
            textInput.placeholder = field.sample ? "e.g. " + field.sample : "contains...";
            textInput.dataset.role = "value";
            textInput.style.maxWidth = "300px";
            inputsDiv.appendChild(textInput);
        }

        row.appendChild(inputsDiv);

        var removeBtn = document.createElement("button");
        removeBtn.className = "filter-remove";
        removeBtn.title = "Remove filter";
        removeBtn.innerHTML = '<i class="bi bi-x"></i>';
        removeBtn.addEventListener("click", function() {
            row.parentNode.removeChild(row);
            delete _activeFilters[field.name];
            refreshAddFieldDropdown();
        });
        row.appendChild(removeBtn);

        return row;
    }

    function refreshAddFieldDropdown() {
        if (!addFieldSelect || !_discoveredSchema) return;

        // Clear existing options
        addFieldSelect.innerHTML = '<option value="">+ Add field...</option>';

        var allExif = _discoveredSchema.exif_fields || [];
        var allIptc = _discoveredSchema.iptc_fields || [];

        if (allExif.length > 0) {
            var exifGroup = document.createElement("optgroup");
            exifGroup.label = "EXIF";
            allExif.forEach(function(f) {
                if (!_activeFilters[f.name]) {
                    var opt = document.createElement("option");
                    opt.value = f.name;
                    opt.textContent = f.name;
                    exifGroup.appendChild(opt);
                }
            });
            if (exifGroup.children.length > 0) {
                addFieldSelect.appendChild(exifGroup);
            }
        }

        if (allIptc.length > 0) {
            var iptcGroup = document.createElement("optgroup");
            iptcGroup.label = "IPTC";
            allIptc.forEach(function(f) {
                if (!_activeFilters[f.name]) {
                    var opt = document.createElement("option");
                    opt.value = f.name;
                    opt.textContent = f.name;
                    iptcGroup.appendChild(opt);
                }
            });
            if (iptcGroup.children.length > 0) {
                addFieldSelect.appendChild(iptcGroup);
            }
        }
    }

    function collectStructuredFilters() {
        var filters = [];
        // Only collect from the Structured tab's filter lists (not Catalog tab)
        var container = document.getElementById("structured-fields");
        if (!container) return filters;
        var rows = container.querySelectorAll(".structured-filter-row");
        rows.forEach(function(row) {
            var fieldName = row.dataset.fieldName;
            var fieldType = row.dataset.fieldType;
            var filterMode = row.dataset.filterMode || "";

            // Special filter modes override type-based collection
            if (filterMode === "regex" || filterMode === "keywords_all") {
                var valEl = row.querySelector('[data-role="value"]');
                var val = valEl ? valEl.value.trim() : "";
                if (val) {
                    filters.push({field: fieldName, op: filterMode, value: val});
                }

            } else if (fieldType === "numeric" || fieldType === "date") {
                var minEl = row.querySelector('[data-role="min"]');
                var maxEl = row.querySelector('[data-role="max"]');
                var minVal = minEl ? minEl.value.trim() : "";
                var maxVal = maxEl ? maxEl.value.trim() : "";

                if (minVal || maxVal) {
                    var filter = {field: fieldName, op: "range"};
                    if (minVal) filter.min = fieldType === "numeric" ? parseFloat(minVal) : minVal;
                    if (maxVal) filter.max = fieldType === "numeric" ? parseFloat(maxVal) : maxVal;
                    filters.push(filter);
                }

            } else if (fieldType === "select") {
                var cbGroup = row.querySelector('[data-role="values"]');
                if (cbGroup) {
                    var selected = [];
                    cbGroup.querySelectorAll('input[type="checkbox"]:checked').forEach(function(cb) {
                        selected.push(cb.value);
                    });
                    if (selected.length > 0) {
                        filters.push({field: fieldName, op: "in", values: selected});
                    }
                }

            } else {
                // generic text — default to contains
                var txtEl = row.querySelector('[data-role="value"]');
                var txtVal = txtEl ? txtEl.value.trim() : "";
                if (txtVal) {
                    filters.push({field: fieldName, op: "contains", value: txtVal});
                }
            }
        });
        return filters;
    }

    var _structuredJobId = null;
    var _structuredPollTimer = null;
    var _structuredStartTime = null;
    var _structuredPerPage = 50;

    function runStructuredSearch() {
        var dir = searchDirInput.value.trim() || photoDirInput.value.trim();
        if (!dir) {
            structuredSearchStatus.innerHTML = '<span style="color:var(--ps-danger)">Please specify a directory.</span>';
            return;
        }

        var filters = collectStructuredFilters();
        if (filters.length === 0) {
            structuredSearchStatus.innerHTML = '<span style="color:var(--ps-danger)">Please set at least one filter value.</span>';
            return;
        }

        var recursive = document.getElementById("search-recursive").checked;

        btnStructuredSearch.disabled = true;
        searchResultsEl.style.display = "none";
        searchResultsEl.innerHTML = "";
        structuredResultsHeader.style.display = "none";
        _structuredStartTime = Date.now();
        _prefetchedPages = {};
        window._searchFiles = [];
        window._searchMetaMap = {};

        // Show cancel button
        var cancelBtn = document.getElementById("btn-structured-cancel");
        if (cancelBtn) cancelBtn.style.display = "";

        function updateSearchProgress() {
            var elapsed = ((Date.now() - _structuredStartTime) / 1000).toFixed(0);
            structuredSearchStatus.innerHTML = '<span class="text-muted">'
                + '<i class="bi bi-arrow-repeat" style="animation:spin 1s linear infinite"></i> '
                + 'Searching... (' + elapsed + 's)</span>';
        }
        updateSearchProgress();
        _structuredPollTimer = setInterval(updateSearchProgress, 1000);

        fetch("/api/search/structured", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({ path: dir, recursive: recursive, filters: filters, logic: "AND" })
        })
        .then(function(res) { return res.json(); })
        .then(function(data) {
            if (data.error) {
                if (_structuredPollTimer) clearInterval(_structuredPollTimer);
                btnStructuredSearch.disabled = false;
                if (cancelBtn) cancelBtn.style.display = "none";
                structuredSearchStatus.innerHTML = '<span style="color:var(--ps-danger)"><i class="bi bi-x-circle"></i> ' + escapeHtml(data.error) + '</span>';
                return;
            }
            _structuredJobId = data.job_id;
            pollStructuredSearch(1);
        })
        .catch(function(err) {
            if (_structuredPollTimer) clearInterval(_structuredPollTimer);
            btnStructuredSearch.disabled = false;
            if (cancelBtn) cancelBtn.style.display = "none";
            structuredSearchStatus.innerHTML = '<span style="color:var(--ps-danger)"><i class="bi bi-x-circle"></i> ' + escapeHtml(String(err)) + '</span>';
        });
    }

    function pollStructuredSearch(page) {
        if (!_structuredJobId) return;
        fetch("/api/search/structured/status/" + _structuredJobId + "?page=" + page + "&per_page=" + _structuredPerPage)
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.status === "running") {
                    setTimeout(function() { pollStructuredSearch(page); }, 1000);
                    return;
                }

                if (_structuredPollTimer) clearInterval(_structuredPollTimer);
                btnStructuredSearch.disabled = false;
                var cancelBtn = document.getElementById("btn-structured-cancel");
                if (cancelBtn) cancelBtn.style.display = "none";
                // Keep job_id for pagination — store separately
                searchResultsEl.dataset.jobId = _structuredJobId;
                _structuredJobId = null;

                if (data.status === "failed" || data.error) {
                    structuredSearchStatus.innerHTML = '<span style="color:var(--ps-danger)"><i class="bi bi-x-circle"></i> ' + escapeHtml(data.error || "Search failed") + '</span>';
                    return;
                }

                var elapsed = ((Date.now() - _structuredStartTime) / 1000).toFixed(1);
                var results = data.results || [];
                var totalMatches = data.matches || 0;
                var totalScanned = data.total_scanned || 0;
                var totalPages = data.total_pages || 1;
                var currentPage = data.page || 1;

                structuredSearchStatus.innerHTML = '';
                structuredResultsHeader.style.display = "block";
                var headerMsg = '<span><i class="bi bi-images"></i> '
                    + totalMatches.toLocaleString() + ' match' + (totalMatches !== 1 ? 'es' : '')
                    + ' of ' + totalScanned.toLocaleString() + ' scanned (' + elapsed + 's)</span>';
                if (totalPages > 1) {
                    headerMsg += ' <span class="text-muted" style="margin-left:8px">Page ' + currentPage + ' of ' + totalPages + '</span>';
                }
                structuredResultsHeader.innerHTML = headerMsg;

                if (results.length === 0 && currentPage === 1) {
                    searchResultsEl.style.display = "none";
                    return;
                }

                // Build file list and meta map for this page
                var files = [];
                var metaMap = {};
                results.forEach(function(r) { files.push(r.file); metaMap[r.file] = r; });
                window._searchFiles = files;
                window._searchMetaMap = metaMap;

                renderStructuredPage(files, metaMap, currentPage, totalPages);
            })
            .catch(function() {
                setTimeout(function() { pollStructuredSearch(page); }, 2000);
            });
    }

    var _prefetchedPages = {};  // page number -> true (already prefetched)

    function renderStructuredPage(files, metaMap, currentPage, totalPages) {
        var html = '<div class="search-results-grid">';
        files.forEach(function(filepath, idx) {
            var m = metaMap[filepath] || {filename: filepath.split("/").pop()};
            var thumbUrl = "/api/thumbnail?path=" + encodeURIComponent(filepath) + "&size=200";
            html += '<div class="search-result-card">';
            html += '<a href="#" class="photo-preview-link" data-idx="' + idx + '">';
            html += '<img src="' + thumbUrl + '" alt="' + escapeHtml(m.filename || "") + '" loading="eager">';
            html += '</a>';
            html += '<div class="search-result-meta">';
            html += '<div class="search-result-filename" title="' + escapeHtml(filepath) + '">' + escapeHtml(m.filename || "") + '</div>';
            if (m.caption) html += '<div class="search-result-field"><span class="search-result-field-label">Caption:</span> ' + escapeHtml(m.caption) + '</div>';
            if (m.comment) html += '<div class="search-result-field"><span class="search-result-field-label">Comment:</span> ' + escapeHtml(m.comment) + '</div>';
            if (m.keywords) html += '<div class="search-result-field"><span class="search-result-field-label">Keywords:</span> ' + escapeHtml(m.keywords) + '</div>';
            html += '</div></div>';
        });
        html += '</div>';

        if (totalPages > 1) {
            html += '<div class="d-flex justify-content-center gap-2 mt-3 align-items-center">';
            if (currentPage > 1)
                html += '<button class="btn btn-sm btn-photoshell structured-page-btn" data-page="' + (currentPage - 1) + '"><i class="bi bi-chevron-left"></i> Prev</button>';
            html += '<span class="text-muted" style="font-size:12px">Page ' + currentPage + ' of ' + totalPages + '</span>';
            if (currentPage < totalPages)
                html += '<button class="btn btn-sm btn-photoshell structured-page-btn" data-page="' + (currentPage + 1) + '">Next <i class="bi bi-chevron-right"></i></button>';
            html += '</div>';
        }

        searchResultsEl.innerHTML = html;
        searchResultsEl.style.display = "block";
        wirePhotoPreviewLinks();

        // Scroll the main container so the top of results is visible
        var appMain = document.querySelector(".app-main");
        if (appMain && searchResultsEl.offsetTop > 0) {
            appMain.scrollTop = searchResultsEl.offsetTop - 60;
        }

        searchResultsEl.querySelectorAll(".structured-page-btn").forEach(function(btn) {
            btn.addEventListener("click", function() {
                var pg = parseInt(btn.dataset.page, 10);
                var storedJobId = searchResultsEl.dataset.jobId;
                if (!storedJobId) return;
                fetch("/api/search/structured/status/" + storedJobId + "?page=" + pg + "&per_page=" + _structuredPerPage)
                    .then(function(r) { return r.json(); })
                    .then(function(d) {
                        if (d.results) {
                            var f2 = [], m2 = {};
                            d.results.forEach(function(r) { f2.push(r.file); m2[r.file] = r; });
                            window._searchFiles = f2;
                            window._searchMetaMap = m2;
                            renderStructuredPage(f2, m2, d.page, d.total_pages);
                        }
                    });
            });
        });

        // Prefetch thumbnails for the next 3 pages
        _prefetchedPages[currentPage] = true;
        prefetchAheadPages(currentPage, totalPages);
    }

    function prefetchAheadPages(currentPage, totalPages) {
        var storedJobId = searchResultsEl.dataset.jobId;
        if (!storedJobId) return;

        var LOOKAHEAD = 3;
        for (var ahead = 1; ahead <= LOOKAHEAD; ahead++) {
            (function(pg) {
                if (pg > totalPages || _prefetchedPages[pg]) return;
                _prefetchedPages[pg] = true;

                fetch("/api/search/structured/status/" + storedJobId + "?page=" + pg + "&per_page=" + _structuredPerPage)
                    .then(function(r) { return r.json(); })
                    .then(function(d) {
                        if (!d.results) return;
                        // Preload each thumbnail into the browser cache
                        d.results.forEach(function(r) {
                            var img = new Image();
                            img.src = "/api/thumbnail?path=" + encodeURIComponent(r.file) + "&size=200";
                        });
                    })
                    .catch(function() {}); // silent — prefetch is best-effort
            })(currentPage + ahead);
        }
    }

    // Cancel structured search
    var btnStructuredCancel = document.getElementById("btn-structured-cancel");
    if (btnStructuredCancel) {
        btnStructuredCancel.addEventListener("click", function() {
            if (_structuredJobId) {
                fetch("/api/cancel/" + _structuredJobId, {method: "POST"});
                _structuredJobId = null;
            }
            if (_structuredPollTimer) clearInterval(_structuredPollTimer);
            btnStructuredSearch.disabled = false;
            btnStructuredCancel.style.display = "none";
            structuredSearchStatus.innerHTML = '<span style="color:var(--ps-warning)"><i class="bi bi-x-circle"></i> Cancelled</span>';
        });
    }

    // ---- Photo preview modal ----

    var photoPreviewModalEl = document.getElementById("photoPreviewModal");
    var photoPreviewModal = new bootstrap.Modal(photoPreviewModalEl);
    var photoPreviewImg = document.getElementById("photo-preview-img");
    var photoPreviewTitle = document.getElementById("photo-preview-title");
    var photoPreviewFooter = document.getElementById("photo-preview-footer");

    // Clear image when modal closes to prevent stale flash on next open
    photoPreviewModalEl.addEventListener("hidden.bs.modal", function() {
        photoPreviewImg.src = "";
        photoPreviewImg.style.display = "none";
    });

    function wirePhotoPreviewLinks() {
        searchResultsEl.querySelectorAll(".photo-preview-link").forEach(function(link) {
            link.addEventListener("click", function(e) {
                e.preventDefault();
                var idx = parseInt(link.dataset.idx, 10);
                openPhotoPreview(idx);
            });
        });
    }

    function wireTextSearchPreviewLinks() {
        textSearchResultsEl.querySelectorAll(".photo-preview-link").forEach(function(link) {
            link.addEventListener("click", function(e) {
                e.preventDefault();
                var idx = parseInt(link.dataset.idx, 10);
                openPhotoPreview(idx);
            });
        });
    }

    // Loading spinner element for preview modal
    var photoPreviewSpinner = document.createElement("div");
    photoPreviewSpinner.className = "preview-loading";
    photoPreviewSpinner.innerHTML = '<i class="bi bi-arrow-repeat" style="font-size:32px;animation:spin 1s linear infinite;color:var(--ps-accent)"></i>';
    photoPreviewImg.parentNode.insertBefore(photoPreviewSpinner, photoPreviewImg);

    function openPhotoPreview(idx) {
        var files = window._searchFiles || [];
        var metaMap = window._searchMetaMap || {};
        if (idx < 0 || idx >= files.length) return;

        var filepath = files[idx];
        var m = metaMap[filepath] || {filename: filepath.split("/").pop(), comment: "", caption: "", keywords: ""};
        var fullUrl = "/api/thumbnail?path=" + encodeURIComponent(filepath) + "&size=1600";

        photoPreviewTitle.textContent = m.filename;

        // Reset rotation
        _previewRotation = 0;
        photoPreviewImg.style.transform = "";

        // Store path for EXIF/IPTC/download buttons
        photoPreviewModalEl.dataset.currentPath = filepath;
        updateDownloadButton(filepath);

        // Hide old image and show spinner while new one loads
        photoPreviewImg.style.display = "none";
        photoPreviewSpinner.style.display = "flex";
        photoPreviewImg.alt = m.filename;

        // Create a new Image to preload — only swap when fully loaded
        var loader = new Image();
        loader.onload = function() {
            photoPreviewImg.src = loader.src;
            photoPreviewImg.style.display = "block";
            photoPreviewSpinner.style.display = "none";
        };
        loader.onerror = function() {
            photoPreviewImg.src = "";
            photoPreviewImg.style.display = "none";
            photoPreviewSpinner.innerHTML = '<i class="bi bi-x-circle" style="font-size:32px;color:var(--ps-danger)"></i>'
                + '<div style="color:var(--ps-text-muted);font-size:12px;margin-top:8px">Failed to load image</div>';
        };
        loader.src = fullUrl;

        // Build footer with metadata — full path first
        var footerHtml = '<div class="preview-meta-filepath">"' + escapeHtml(filepath) + '"</div>';
        if (m.caption) {
            footerHtml += '<div class="preview-meta-field"><span class="preview-meta-label">Caption</span>' + escapeHtml(m.caption) + '</div>';
        }
        if (m.comment) {
            footerHtml += '<div class="preview-meta-field"><span class="preview-meta-label">Summary</span>' + escapeHtml(m.comment) + '</div>';
        }
        if (m.keywords) {
            footerHtml += '<div class="preview-meta-field"><span class="preview-meta-label">Keywords</span>' + escapeHtml(m.keywords) + '</div>';
        }
        if (!m.caption && !m.comment && !m.keywords) {
            footerHtml += '<div class="preview-meta-field" style="color:var(--ps-text-dim)">No metadata available</div>';
        }
        photoPreviewFooter.innerHTML = footerHtml;

        photoPreviewModal.show();
    }

    // ---- Catalog ----

    var catalogStatus = document.getElementById("catalog-status");
    var catalogLog = document.getElementById("catalog-log");
    var catalogResults = document.getElementById("catalog-results");
    var catalogResultsGrid = document.getElementById("catalog-results-grid");
    var catalogResultsHeader = document.getElementById("catalog-results-header");
    var catalogResultsPagination = document.getElementById("catalog-results-pagination");
    var catalogSearchQuery = document.getElementById("catalog-search-query");
    var catalogJobId = null;
    var catalogPollTimer = null;
    var catalogCurrentPage = 1;

    function getCatalogDir() {
        return document.getElementById("search-dir").value.trim() || photoDirInput.value.trim();
    }

    function checkCatalogStatus() {
        var dir = getCatalogDir();
        if (!dir) {
            catalogStatus.textContent = "Enter a directory above to check for an existing catalog.";
            return;
        }
        catalogStatus.innerHTML = '<i class="bi bi-hourglass-split"></i> Checking catalog...';
        fetch("/api/catalog/status?path=" + encodeURIComponent(dir))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.exists && data.stats) {
                    var s = data.stats;
                    catalogStatus.innerHTML =
                        '<i class="bi bi-database-check" style="color:var(--ps-success)"></i> ' +
                        '<strong>' + s.total_files + '</strong> files indexed' +
                        ' | ' + s.camera_models + ' camera' + (s.camera_models !== 1 ? 's' : '') +
                        ' | GPS: ' + s.with_gps +
                        ' | Keywords: ' + s.with_keywords +
                        (s.earliest_date ? ' | ' + s.earliest_date.split(' ')[0] + ' \u2013 ' + s.latest_date.split(' ')[0] : '') +
                        ' <small style="color:var(--ps-text-dim)">(' + (s.db_size / 1024 / 1024).toFixed(1) + ' MB)</small>';
                } else {
                    catalogStatus.innerHTML =
                        '<i class="bi bi-database-x" style="color:var(--ps-text-dim)"></i> ' +
                        'No catalog found. Click <strong>Build</strong> to create one.';
                }
            })
            .catch(function() {
                catalogStatus.textContent = "Failed to check catalog status";
            });
    }

    // Check catalog status when the Catalog tab is shown
    document.getElementById("tab-catalog").addEventListener("shown.bs.tab", function() {
        checkCatalogStatus();
    });

    // Auto-validate directory and check catalog on paste/input in the shared search-dir field
    var catalogDirTimer = null;
    var searchDirInput = document.getElementById("search-dir");

    function onSearchDirChanged() {
        var dir = searchDirInput.value.trim();
        if (!dir) {
            catalogStatus.textContent = "Enter a directory above to check for an existing catalog.";
            return;
        }

        catalogStatus.innerHTML = '<i class="bi bi-hourglass-split"></i> Validating...';

        fetch("/api/validate_folder?path=" + encodeURIComponent(dir))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.valid) {
                    searchDirInput.classList.remove("is-invalid");
                    searchDirInput.classList.add("is-valid");
                    if (data.path && data.path !== dir) {
                        searchDirInput.value = data.path;
                    }
                    checkCatalogStatus();
                    _aiSearchCheckCatalog();
                } else {
                    searchDirInput.classList.remove("is-valid");
                    searchDirInput.classList.add("is-invalid");
                    catalogStatus.innerHTML = '<i class="bi bi-x-circle" style="color:var(--ps-danger)"></i> ' + (data.reason || "Invalid directory");
                }
            })
            .catch(function() {
                catalogStatus.textContent = "Validation failed";
            });
    }

    searchDirInput.addEventListener("paste", function() {
        clearTimeout(catalogDirTimer);
        setTimeout(onSearchDirChanged, 50);
    });

    searchDirInput.addEventListener("input", function() {
        clearTimeout(catalogDirTimer);
        catalogDirTimer = setTimeout(onSearchDirChanged, 600);
    });

    function startCatalogJob(mode, excludeDirs) {
        var dir = getCatalogDir();
        if (!dir) { alert("Enter a directory first."); return; }

        var body = {
            path: dir,
            mode: mode,
            file_types: document.getElementById("catalog-file-types").value.trim(),
            depth: parseInt(document.getElementById("catalog-depth").value) || 0,
            file_pattern: document.getElementById("catalog-file-pattern").value.trim(),
            folder_pattern: document.getElementById("catalog-folder-pattern").value.trim(),
        };
        if (excludeDirs && excludeDirs.length > 0) {
            body.exclude_dirs = excludeDirs;
        }

        catalogLog.textContent = "Starting catalog " + mode + "...\n";
        catalogLog.style.display = "block";
        document.getElementById("catalog-progress").style.display = "block";
        document.getElementById("catalog-progress-bar").style.width = "0%";
        document.getElementById("catalog-progress-pct").textContent = "0%";
        document.getElementById("catalog-progress-text").textContent = "Starting...";

        fetch("/api/catalog/build", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(body)
        })
        .then(function(res) { return res.json(); })
        .then(function(data) {
            if (data.error) {
                catalogLog.textContent += "Error: " + data.error + "\n";
                document.getElementById("catalog-progress").style.display = "none";
                return;
            }
            catalogJobId = data.job_id;
            pollCatalogJob();
        })
        .catch(function(err) {
            catalogLog.textContent += "Request failed: " + err + "\n";
            document.getElementById("catalog-progress").style.display = "none";
        });
    }

    function parseCatalogProgress(log) {
        // Parse "[NN%] X/Y files indexed (batch M/N)" from log lines
        var lines = log.split("\n");
        for (var i = lines.length - 1; i >= 0; i--) {
            var match = lines[i].match(/\[(\d+)%\]\s+(\d+)\/(\d+)\s+files indexed/);
            if (match) {
                return {pct: parseInt(match[1]), indexed: parseInt(match[2]), total: parseInt(match[3])};
            }
        }
        // Check for "Files found: N" as initial state
        for (var j = lines.length - 1; j >= 0; j--) {
            var foundMatch = lines[j].match(/Files found:\s+(\d+)/);
            if (foundMatch) {
                return {pct: 0, indexed: 0, total: parseInt(foundMatch[1])};
            }
        }
        return null;
    }

    function pollCatalogJob() {
        if (!catalogJobId) return;
        catalogPollTimer = setInterval(function() {
            fetch("/api/status/" + catalogJobId)
                .then(function(res) { return res.json(); })
                .then(function(data) {
                    catalogLog.textContent = data.log;
                    catalogLog.scrollTop = catalogLog.scrollHeight;

                    // Update progress bar
                    var prog = parseCatalogProgress(data.log);
                    if (prog) {
                        document.getElementById("catalog-progress-bar").style.width = prog.pct + "%";
                        document.getElementById("catalog-progress-pct").textContent = prog.pct + "%";
                        document.getElementById("catalog-progress-text").textContent =
                            prog.indexed + " / " + prog.total + " files indexed";
                    }

                    if (data.status !== "running") {
                        clearInterval(catalogPollTimer);
                        catalogJobId = null;
                        // Final progress
                        document.getElementById("catalog-progress-bar").style.width = "100%";
                        document.getElementById("catalog-progress-pct").textContent = "Done";
                        if (prog) {
                            document.getElementById("catalog-progress-text").textContent =
                                prog.indexed + " files indexed";
                        }
                        checkCatalogStatus();
                    }
                })
                .catch(function() {});
        }, 1000);
    }

    document.getElementById("btn-catalog-build").addEventListener("click", function() {
        var dir = getCatalogDir();
        if (!dir) { alert("Enter a directory first."); return; }

        // Check for existing subcatalogs before building
        catalogStatus.innerHTML = '<i class="bi bi-hourglass-split"></i> Checking for existing subcatalogs...';

        fetch("/api/catalog/subcatalogs?path=" + encodeURIComponent(dir))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                var subs = data.subcatalogs || [];
                if (subs.length === 0) {
                    if (!confirm("Build a new catalog? This will replace any existing one.")) return;
                    startCatalogJob("build");
                } else {
                    // Show subcatalog info and ask user
                    var msg = "Found " + subs.length + " subfolder" + (subs.length > 1 ? "s" : "") + " with existing catalogs:\n\n";
                    subs.forEach(function(s) {
                        msg += "  \u2022 " + s.relative + " (" + s.total_files + " files)\n";
                    });
                    msg += "\nChoose an action:\n";
                    msg += "  OK = Rebuild everything (replaces all subcatalogs)\n";
                    msg += "  Cancel = Skip those subfolders (keep their catalogs)";

                    if (confirm(msg)) {
                        startCatalogJob("build");
                    } else {
                        // Build with exclusions
                        startCatalogJob("build", subs.map(function(s) { return s.path; }));
                    }
                }
            })
            .catch(function() {
                if (!confirm("Build a new catalog? This will replace any existing one.")) return;
                startCatalogJob("build");
            });
    });

    document.getElementById("btn-catalog-update").addEventListener("click", function() {
        startCatalogJob("update");
    });

    document.getElementById("btn-catalog-prune").addEventListener("click", function() {
        startCatalogJob("prune");
    });

    document.getElementById("btn-catalog-remove").addEventListener("click", function() {
        var dir = getCatalogDir();
        if (!dir) return;
        if (!confirm("Delete the catalog database? This cannot be undone.")) return;
        fetch("/api/catalog/remove", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({path: dir})
        })
        .then(function(res) { return res.json(); })
        .then(function(data) {
            if (data.ok) {
                catalogResults.style.display = "none";
                catalogLog.style.display = "none";
                checkCatalogStatus();
            }
        });
    });

    // Catalog search (overridden below to include structured filters)
    function runCatalogSearch(page) {}

    function prefetchCatalogPages(currentPage, totalPages) {
        // Prefetch thumbnails for the next 3 pages
        var dir = getCatalogDir();
        var query = catalogSearchQuery.value.trim();
        var filters = collectCatalogFilters();

        for (var ahead = 1; ahead <= 3; ahead++) {
            var nextPage = currentPage + ahead;
            if (nextPage > totalPages) break;

            var url = "/api/catalog/search?path=" + encodeURIComponent(dir) +
                      "&q=" + encodeURIComponent(query) +
                      "&page=" + nextPage + "&per_page=50";
            if (filters.length > 0) {
                url += "&filters=" + encodeURIComponent(JSON.stringify(filters));
            }

            (function(prefetchUrl) {
                fetch(prefetchUrl)
                    .then(function(res) { return res.json(); })
                    .then(function(data) {
                        if (!data.results) return;
                        data.results.forEach(function(r) {
                            var img = new Image();
                            img.src = "/api/thumbnail?path=" + encodeURIComponent(r.file_path) + "&size=200";
                        });
                    })
                    .catch(function() {});
            })(url);
        }
    }

    var catalogResultFiles = [];  // store for preview modal

    function openCatalogPreview(idx) {
        if (idx < 0 || idx >= catalogResultFiles.length) return;
        var r = catalogResultFiles[idx];
        var modalEl = document.getElementById("photoPreviewModal");
        var modal = bootstrap.Modal.getOrCreateInstance(modalEl);
        var previewImg = document.getElementById("photo-preview-img");
        var footer = document.getElementById("photo-preview-footer");
        var spinner = modalEl.querySelector(".preview-loading");

        previewImg.src = "";
        previewImg.style.display = "none";
        previewImg.alt = r.file_name;
        if (spinner) spinner.style.display = "flex";

        var loader = new Image();
        loader.onload = function() {
            previewImg.src = loader.src;
            previewImg.style.display = "block";
            if (spinner) spinner.style.display = "none";
        };
        loader.onerror = function() {
            previewImg.alt = "Failed to load: " + r.file_name;
            if (spinner) spinner.style.display = "none";
        };
        loader.src = "/api/thumbnail?path=" + encodeURIComponent(r.file_path) + "&size=1200";

        // Store path for EXIF/IPTC/download buttons
        modalEl.dataset.currentPath = r.file_path;
        updateDownloadButton(r.file_path);

        // Reset rotation
        _previewRotation = 0;
        previewImg.style.transform = "";

        // Hide metadata panel
        document.getElementById("preview-metadata-panel").style.display = "none";

        // Build footer with catalog metadata — full path first
        footer.innerHTML = "";
        if (r.file_path) {
            var pathEl = document.createElement("div");
            pathEl.className = "preview-meta-filepath";
            pathEl.textContent = '"' + r.file_path + '"';
            footer.appendChild(pathEl);
        }

        var fields = [];
        if (r.model) fields.push(["Camera", r.model]);
        if (r.lens_model) fields.push(["Lens", r.lens_model]);
        if (r.date_time_original) fields.push(["Date", r.date_time_original]);
        if (r.f_number) fields.push(["Aperture", "f/" + r.f_number]);
        if (r.focal_length) fields.push(["Focal", r.focal_length + "mm"]);
        if (r.iso) fields.push(["ISO", r.iso]);
        if (r.image_width && r.image_height) fields.push(["Size", r.image_width + "\u00d7" + r.image_height]);
        if (r.gps_latitude && r.gps_longitude) fields.push(["GPS", Number(r.gps_latitude).toFixed(4) + ", " + Number(r.gps_longitude).toFixed(4)]);
        if (r.headline) fields.push(["Headline", r.headline]);
        if (r.caption) fields.push(["Caption", r.caption]);
        if (r.keywords) fields.push(["Keywords", r.keywords]);
        if (r.city || r.state || r.country) fields.push(["Location", [r.city, r.state, r.country].filter(Boolean).join(", ")]);

        fields.forEach(function(pair) {
            var div = document.createElement("div");
            div.className = "preview-meta-field";
            var label = document.createElement("span");
            label.className = "preview-meta-label";
            label.textContent = pair[0];
            div.appendChild(label);
            div.appendChild(document.createTextNode(pair[1]));
            footer.appendChild(div);
        });

        document.getElementById("photo-preview-title").textContent = r.file_name;
        modal.show();
    }

    function renderCatalogResults(results) {
        catalogResultsGrid.innerHTML = "";
        catalogResultFiles = results;
        if (results.length === 0) return;

        results.forEach(function(r, idx) {
            var card = document.createElement("div");
            card.className = "search-result-card";
            card.style.cursor = "pointer";

            card.addEventListener("click", function() {
                openCatalogPreview(idx);
            });

            var img = document.createElement("img");
            img.loading = "eager";
            img.src = "/api/thumbnail?path=" + encodeURIComponent(r.file_path) + "&size=200";
            img.alt = r.file_name;
            card.appendChild(img);

            var meta = document.createElement("div");
            meta.className = "search-result-meta";

            var fn = document.createElement("div");
            fn.className = "search-result-filename";
            fn.textContent = r.file_name;
            meta.appendChild(fn);

            var details = [];
            if (r.model) details.push(r.model);
            if (r.date_time_original) details.push(r.date_time_original.split(" ")[0]);
            if (r.focal_length) details.push(r.focal_length + "mm");
            if (r.f_number) details.push("f/" + r.f_number);
            if (r.iso) details.push("ISO " + r.iso);

            if (details.length > 0) {
                var detailEl = document.createElement("div");
                detailEl.className = "search-result-field";
                detailEl.textContent = details.join(" \u00b7 ");
                meta.appendChild(detailEl);
            }

            // EXIF summary (from extract_photo_summary.sh)
            var catSummary = _bestSummary(r);
            if (catSummary) {
                var sumEl = document.createElement("div");
                sumEl.className = "search-result-field";
                sumEl.style.fontSize = "10px";
                sumEl.style.color = "var(--ps-text-muted)";
                sumEl.textContent = catSummary;
                meta.appendChild(sumEl);
            }

            if (r.headline) {
                var hl = document.createElement("div");
                hl.className = "search-result-field";
                hl.style.color = "var(--ps-accent)";
                hl.textContent = r.headline;
                meta.appendChild(hl);
            }

            if (r.keywords) {
                var kw = document.createElement("div");
                kw.className = "search-result-field";
                kw.style.fontSize = "10px";
                kw.textContent = r.keywords;
                meta.appendChild(kw);
            }

            card.appendChild(meta);
            catalogResultsGrid.appendChild(card);
        });
    }

    function renderCatalogPagination(currentPage, totalPages) {
        catalogResultsPagination.innerHTML = "";
        if (totalPages <= 1) return;

        if (currentPage > 1) {
            var prev = document.createElement("button");
            prev.type = "button";
            prev.className = "btn btn-sm btn-photoshell";
            prev.textContent = "\u2190 Previous";
            prev.addEventListener("click", function() { runCatalogSearch(currentPage - 1); });
            catalogResultsPagination.appendChild(prev);
        }

        var info = document.createElement("span");
        info.style.cssText = "font-size:12px;color:var(--ps-text-muted);align-self:center";
        info.textContent = "Page " + currentPage + " of " + totalPages;
        catalogResultsPagination.appendChild(info);

        if (currentPage < totalPages) {
            var next = document.createElement("button");
            next.type = "button";
            next.className = "btn btn-sm btn-photoshell";
            next.textContent = "Next \u2192";
            next.addEventListener("click", function() { runCatalogSearch(currentPage + 1); });
            catalogResultsPagination.appendChild(next);
        }
    }

    document.getElementById("btn-catalog-search").addEventListener("click", function() {
        runCatalogSearch(1);
    });

    catalogSearchQuery.addEventListener("keydown", function(e) {
        if (e.key === "Enter") {
            e.preventDefault();
            runCatalogSearch(1);
        }
    });

    // ---- Catalog Structured Filters (same pattern as Structured tab) ----

    var _catalogSchema = null;
    var _catalogActiveFilters = {};
    var catalogExifList = document.getElementById("catalog-exif-filter-list");
    var catalogIptcList = document.getElementById("catalog-iptc-filter-list");
    var catalogAddFieldSelect = document.getElementById("catalog-add-field");

    document.getElementById("btn-catalog-discover").addEventListener("click", function() {
        var dir = getCatalogDir();
        if (!dir) return;
        var status = document.getElementById("catalog-discover-status");
        status.innerHTML = '<i class="bi bi-hourglass-split"></i> Discovering fields...';

        fetch("/api/catalog/discover?path=" + encodeURIComponent(dir))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) { status.textContent = data.error; return; }
                _catalogSchema = data;
                var total = (data.exif_fields || []).length + (data.iptc_fields || []).length;
                status.innerHTML = '<span style="color:var(--ps-success)">' + total + ' fields discovered</span>';

                // Render default fields
                catalogExifList.innerHTML = "";
                catalogIptcList.innerHTML = "";
                _catalogActiveFilters = {};

                // Show default fields: model, date, iso, f_number, focal_length, keywords, headline
                var defaults = ["model", "date_time_original", "iso", "f_number", "focal_length", "keywords", "headline"];
                var allFields = (data.exif_fields || []).concat(data.iptc_fields || []);
                defaults.forEach(function(fieldCol) {
                    var f = allFields.find(function(x) { return x.field === fieldCol; });
                    if (f) addCatalogFilterField(f);
                });

                refreshCatalogAddFieldDropdown();
                document.getElementById("catalog-structured-fields").style.display = "";
            })
            .catch(function() { status.textContent = "Failed to discover fields"; });
    });

    function addCatalogFilterField(field) {
        if (_catalogActiveFilters[field.field]) return;
        _catalogActiveFilters[field.field] = true;

        // Reuse the exact same renderFilterRow function from the Structured tab
        var row = renderFilterRow(field, field.field in _IPTC_COLUMNS_SET ? "iptc" : "exif");

        // Override the remove handler to work with catalog state
        var removeBtn = row.querySelector(".filter-remove");
        if (removeBtn) {
            // Remove old handler by cloning
            var newBtn = removeBtn.cloneNode(true);
            removeBtn.parentNode.replaceChild(newBtn, removeBtn);
            newBtn.addEventListener("click", function() {
                row.parentNode.removeChild(row);
                delete _catalogActiveFilters[field.field];
                refreshCatalogAddFieldDropdown();
            });
        }

        if (field.field in _IPTC_COLUMNS_SET) {
            catalogIptcList.appendChild(row);
        } else {
            catalogExifList.appendChild(row);
        }
    }

    function refreshCatalogAddFieldDropdown() {
        if (!_catalogSchema) return;
        catalogAddFieldSelect.innerHTML = '<option value="">+ Add field...</option>';
        var allFields = (_catalogSchema.exif_fields || []).concat(_catalogSchema.iptc_fields || []);
        allFields.forEach(function(f) {
            if (_catalogActiveFilters[f.field]) return;
            var opt = document.createElement("option");
            opt.value = f.field;
            opt.textContent = f.name;
            catalogAddFieldSelect.appendChild(opt);
        });
    }

    catalogAddFieldSelect.addEventListener("change", function() {
        var fieldCol = catalogAddFieldSelect.value;
        if (!fieldCol || !_catalogSchema) return;
        var allFields = (_catalogSchema.exif_fields || []).concat(_catalogSchema.iptc_fields || []);
        var field = allFields.find(function(f) { return f.field === fieldCol; });
        if (field) {
            addCatalogFilterField(field);
            refreshCatalogAddFieldDropdown();
        }
        catalogAddFieldSelect.value = "";
    });

    // Set for quick IPTC lookup
    var _IPTC_COLUMNS_SET = {"headline":1,"caption":1,"keywords":1,"copyright":1,"credit":1,"source":1,"city":1,"state":1,"country":1};

    function collectCatalogFilters() {
        var filters = [];
        var containers = [catalogExifList, catalogIptcList];
        containers.forEach(function(container) {
            container.querySelectorAll(".structured-filter-row").forEach(function(row) {
                var fieldCol = row.dataset.fieldName;
                var filterMode = row.dataset.filterMode || "";
                var fieldType = row.dataset.fieldType || "text";

                if (filterMode === "regex" || filterMode === "keywords_all") {
                    var valEl = row.querySelector('[data-role="value"]');
                    var val = valEl ? valEl.value.trim() : "";
                    if (val) filters.push({field: fieldCol, op: "contains", value: val});
                } else if (fieldType === "numeric" || fieldType === "date") {
                    var minEl = row.querySelector('[data-role="min"]');
                    var maxEl = row.querySelector('[data-role="max"]');
                    var minVal = minEl ? minEl.value.trim() : "";
                    var maxVal = maxEl ? maxEl.value.trim() : "";
                    if (minVal || maxVal) {
                        filters.push({field: fieldCol, op: "range", min: minVal || null, max: maxVal || null});
                    }
                } else if (fieldType === "select") {
                    var cbGroup = row.querySelector('[data-role="values"]');
                    if (cbGroup) {
                        var checked = [];
                        cbGroup.querySelectorAll("input:checked").forEach(function(cb) {
                            checked.push(cb.value);
                        });
                        if (checked.length > 0) filters.push({field: fieldCol, op: "in", values: checked});
                    }
                } else {
                    var textEl = row.querySelector('[data-role="value"]');
                    var textVal = textEl ? textEl.value.trim() : "";
                    if (textVal) filters.push({field: fieldCol, op: "contains", value: textVal});
                }
            });
        });
        return filters;
    }

    // Wire up the structured search button
    document.getElementById("btn-catalog-structured-search").addEventListener("click", function() {
        runCatalogSearch(1);
    });

    // Include structured filters in catalog search
    var _origRunCatalogSearch = runCatalogSearch;
    runCatalogSearch = function(page) {
        var dir = getCatalogDir();
        var query = catalogSearchQuery.value.trim();
        if (!dir) return;

        catalogCurrentPage = page || 1;
        catalogResultsHeader.textContent = "Searching...";
        catalogResults.style.display = "block";
        catalogResultsGrid.innerHTML = "";
        catalogResultsPagination.innerHTML = "";

        var filters = collectCatalogFilters();
        var url = "/api/catalog/search?path=" + encodeURIComponent(dir) +
                  "&q=" + encodeURIComponent(query) +
                  "&page=" + catalogCurrentPage + "&per_page=50";
        if (filters.length > 0) {
            url += "&filters=" + encodeURIComponent(JSON.stringify(filters));
        }

        fetch(url)
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) {
                    catalogResultsHeader.textContent = data.error;
                    return;
                }
                catalogResultsHeader.textContent =
                    data.total + " result" + (data.total !== 1 ? "s" : "") +
                    " (page " + data.page + " of " + data.total_pages + ")";
                renderCatalogResults(data.results);
                renderCatalogPagination(data.page, data.total_pages);
                prefetchCatalogPages(data.page, data.total_pages);
            })
            .catch(function() {
                catalogResultsHeader.textContent = "Search failed";
            });
    };

    // ---- Backup Folder ----

    var btnBackupEstimate = document.getElementById("btn-backup-estimate");
    var btnBackupRun      = document.getElementById("btn-backup-run");
    var btnBackupCancel   = document.getElementById("btn-backup-cancel");
    var backupLog         = document.getElementById("backup-log");
    var backupEstimateEl  = document.getElementById("backup-estimate");
    var backupDestInput   = document.getElementById("backup-dest");
    var backupRecursive   = document.getElementById("backup-recursive");
    var backupJobId       = null;
    var backupPollTimer   = null;

    document.getElementById("btn-backup-browse-dest").addEventListener("click", function() {
        browserTarget = "backup-dest";
        var startPath = backupDestInput.value.trim() || photoDirInput.value.trim() || "/";
        browseToPath(startPath);
        browserModal.show();
    });

    function getBackupPayload() {
        return {
            source: photoDirInput.value.trim(),
            dest: backupDestInput.value.trim(),
            recursive: backupRecursive.checked
        };
    }

    btnBackupEstimate.addEventListener("click", function() {
        var payload = getBackupPayload();
        if (!payload.source) {
            alert("Please specify a source folder or set a workflow directory.");
            return;
        }

        backupEstimateEl.innerHTML = '<span class="text-muted"><i class="bi bi-hourglass-split"></i> Estimating...</span>';
        backupEstimateEl.style.display = "block";

        fetch("/api/backup/estimate", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(payload)
        })
        .then(function(res) { return res.json(); })
        .then(function(data) {
            if (data.error) {
                backupEstimateEl.innerHTML = '<span class="be-error"><i class="bi bi-x-circle"></i> ' + escapeHtml(data.error) + '</span>';
                return;
            }

            var html = '<div class="be-grid">';
            html += '<div class="be-item"><span class="be-label">Source</span><span class="be-value">' + escapeHtml(data.source) + '</span></div>';
            html += '<div class="be-item"><span class="be-label">Destination</span><span class="be-value">' + escapeHtml(data.dest) + '</span></div>';
            html += '<div class="be-item"><span class="be-label">Files</span><span class="be-value">' + data.file_count;
            if (data.recursive && data.dir_count > 0) {
                html += ' <small>(' + data.dir_count + ' subdirs)</small>';
            }
            html += '</span></div>';
            html += '<div class="be-item"><span class="be-label">Source size</span><span class="be-value">' + escapeHtml(data.size_human) + '</span></div>';
            html += '<div class="be-item"><span class="be-label">Est. archive</span><span class="be-value">' + escapeHtml(data.estimated_archive_human) + '</span></div>';

            var spaceClass = data.space_ok ? "be-space-ok" : "be-space-warn";
            html += '<div class="be-item"><span class="be-label">Available space</span><span class="be-value ' + spaceClass + '">' + escapeHtml(data.avail_human);
            if (!data.space_ok) {
                html += ' <i class="bi bi-exclamation-triangle-fill"></i> insufficient';
            }
            html += '</span></div>';
            html += '</div>';

            backupEstimateEl.innerHTML = html;
        })
        .catch(function(err) {
            backupEstimateEl.innerHTML = '<span class="be-error"><i class="bi bi-x-circle"></i> Estimate failed: ' + escapeHtml(String(err)) + '</span>';
        });
    });

    btnBackupRun.addEventListener("click", function() {
        var payload = getBackupPayload();
        if (!payload.source) {
            alert("Please specify a source folder or set a workflow directory.");
            return;
        }

        btnBackupRun.disabled = true;
        btnBackupEstimate.disabled = true;
        btnBackupCancel.style.display = "inline-block";
        backupLog.style.display = "block";
        backupLog.classList.add("active");
        backupLog.textContent = "Starting backup of " + payload.source + " ...\n";

        fetch("/api/backup/run", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(payload)
        })
        .then(function(res) { return res.json(); })
        .then(function(body) {
            if (body.error) {
                backupLog.textContent = "Error: " + body.error;
                btnBackupRun.disabled = false;
                btnBackupEstimate.disabled = false;
                btnBackupCancel.style.display = "none";
                return;
            }
            backupJobId = body.job_id;
            startBackupPolling();
        })
        .catch(function(err) {
            backupLog.textContent = "Request failed: " + err;
            btnBackupRun.disabled = false;
            btnBackupEstimate.disabled = false;
            btnBackupCancel.style.display = "none";
        });
    });

    btnBackupCancel.addEventListener("click", function() {
        if (!backupJobId) return;
        fetch("/api/cancel/" + backupJobId, {method: "POST"});
    });

    function startBackupPolling() {
        backupPollTimer = setInterval(function() {
            if (!backupJobId) return;
            fetch("/api/status/" + backupJobId)
                .then(function(res) { return res.json(); })
                .then(function(data) {
                    backupLog.textContent = data.log;
                    backupLog.scrollTop = backupLog.scrollHeight;
                    if (data.status !== "running") {
                        clearInterval(backupPollTimer);
                        btnBackupRun.disabled = false;
                        btnBackupEstimate.disabled = false;
                        btnBackupCancel.style.display = "none";
                        backupJobId = null;
                    }
                })
                .catch(function() { /* ignore transient errors */ });
        }, 1000);
    }

    // ---- Reset button ----

    document.getElementById("btn-reset").addEventListener("click", function() {
        if (!confirm("Reset all workflow settings to defaults?")) return;

        // Uncheck all step checkboxes
        document.querySelectorAll(".section-toggle").forEach(function(cb) {
            cb.checked = false;
        });

        // Reset all text/number inputs to defaults
        form.querySelectorAll("input[type=text], input[type=number]").forEach(function(el) {
            el.value = el.defaultValue;
        });

        // Reset all selects to first option
        form.querySelectorAll("select").forEach(function(sel) {
            sel.selectedIndex = 0;
        });

        // Reset all checkboxes inside step configs to defaults
        document.querySelectorAll(".step-config input[type=checkbox]").forEach(function(cb) {
            cb.checked = cb.defaultChecked;
        });
        document.querySelectorAll(".step-config input[type=text], .step-config input[type=number]").forEach(function(el) {
            el.value = el.defaultValue;
        });
        document.querySelectorAll(".step-config select").forEach(function(sel) {
            sel.selectedIndex = 0;
        });

        // Clear step selection order and restore all step checkboxes
        selectionOrder = [];
        _syncPhotofoldersExclusion();
        updateStepSequencing();

        // Close inspector
        closeInspector();

        // Reset preset dropdown
        if (presetSelect) presetSelect.value = "";

        // Clear validation state
        folderValid = false;
        photoDirInput.classList.remove("is-valid", "is-invalid");
        setFolderStatus("");
        hideFolderMetaStats();
        hidePhotoThumbs();
        hideContentViewTabs();
        updateHeaderMeta(null);
        lastResolvedPath = "";
    });

    // ---- Drag-and-Drop folder selection ----

    var dropOverlay = document.getElementById("drop-overlay");
    var dragCounter = 0;

    document.addEventListener("dragenter", function(e) {
        e.preventDefault();
        dragCounter++;
        if (dragCounter === 1) {
            dropOverlay.classList.add("active");
        }
    });

    document.addEventListener("dragover", function(e) {
        e.preventDefault();
        e.dataTransfer.dropEffect = "copy";
    });

    document.addEventListener("dragleave", function(e) {
        e.preventDefault();
        dragCounter--;
        if (dragCounter <= 0) {
            dragCounter = 0;
            dropOverlay.classList.remove("active");
        }
    });

    document.addEventListener("drop", function(e) {
        e.preventDefault();
        dragCounter = 0;
        dropOverlay.classList.remove("active");

        // Try to extract a folder path from the dropped items
        var items = e.dataTransfer.items;
        if (items && items.length > 0) {
            var entry = items[0].webkitGetAsEntry && items[0].webkitGetAsEntry();
            if (entry && entry.isDirectory) {
                // Directory dropped — fullPath gives the relative path
                // For local Flask, we need the absolute path from the file list
                photoDirInput.value = entry.fullPath;
                validateFolder(entry.fullPath);
                return;
            }
        }

        // Fallback: extract directory from dropped files' webkitRelativePath
        var files = e.dataTransfer.files;
        if (files && files.length > 0) {
            var relPath = files[0].webkitRelativePath;
            if (relPath) {
                // webkitRelativePath is "folder/subfolder/file.jpg" — extract the top folder
                var parts = relPath.split("/");
                if (parts.length > 1) {
                    photoDirInput.value = parts[0];
                    validateFolder(parts[0]);
                    return;
                }
            }
            // Last resort: show a hint
            focusFolderInput();
            photoDirInput.placeholder = "Paste the folder path here (browser security prevents auto-fill)";
        }
    });

    // ---- Stock Compliance: sync agency checkboxes + result overlays ----

    function _syncStockAgencies() {
        var hidden = document.getElementById("sc-agencies-hidden");
        if (!hidden) return;
        var checked = [];
        document.querySelectorAll(".sc-agency-cb:checked").forEach(function(cb) {
            checked.push(cb.value);
        });
        hidden.value = checked.join(",");
    }

    document.querySelectorAll(".sc-agency-cb").forEach(function(cb) {
        cb.addEventListener("change", _syncStockAgencies);
    });
    _syncStockAgencies();

    var _stockComplianceResults = null;

    function fetchStockComplianceResults(dirPath) {
        if (!dirPath) return;
        fetch("/api/stock_compliance_results?path=" + encodeURIComponent(dirPath))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (!data.has_results) {
                    _stockComplianceResults = null;
                    return;
                }
                _stockComplianceResults = {};
                (data.results || []).forEach(function(r) {
                    _stockComplianceResults[r.file] = r;
                });
                _overlayComplianceTags();
            })
            .catch(function() { _stockComplianceResults = null; });
    }

    function _overlayComplianceTags() {
        if (!_stockComplianceResults) return;
        photoThumbsGrid.querySelectorAll(".photo-thumb-item").forEach(function(item) {
            // Remove any existing compliance tags
            item.querySelectorAll(".sc-tag").forEach(function(t) { t.remove(); });

            var fp = item.dataset.filepath;
            if (!fp) return;
            var fname = fp.split("/").pop().split("\\").pop();
            var r = _stockComplianceResults[fname];
            if (!r) return;

            var failCount = 0;
            var warnCount = 0;
            var agencies = r.agencies || {};
            for (var sname in agencies) {
                var a = agencies[sname];
                failCount += (a.issues || []).length;
                warnCount += (a.warnings || []).length;
            }

            if (failCount === 0 && warnCount === 0) return;

            var tagContainer = document.createElement("div");
            tagContainer.className = "sc-tag-container";

            if (failCount > 0) {
                var failTag = document.createElement("span");
                failTag.className = "sc-tag sc-tag-fail";
                failTag.textContent = failCount + " fail";
                failTag.addEventListener("click", function(e) {
                    e.stopPropagation();
                    _openComplianceModal(r);
                });
                tagContainer.appendChild(failTag);
            }

            if (warnCount > 0) {
                var warnTag = document.createElement("span");
                warnTag.className = "sc-tag sc-tag-warn";
                warnTag.textContent = warnCount + " warn";
                warnTag.addEventListener("click", function(e) {
                    e.stopPropagation();
                    _openComplianceModal(r);
                });
                tagContainer.appendChild(warnTag);
            }

            // Insert tags after the image, before thumb-meta
            var meta = item.querySelector(".thumb-meta");
            if (meta) {
                item.insertBefore(tagContainer, meta);
            } else {
                item.appendChild(tagContainer);
            }
        });
    }

    function _openComplianceModal(r) {
        var modal = document.getElementById("complianceModal");
        if (!modal) {
            // Create the modal dynamically on first use
            modal = document.createElement("div");
            modal.className = "modal fade";
            modal.id = "complianceModal";
            modal.tabIndex = -1;
            modal.innerHTML =
                '<div class="modal-dialog modal-lg modal-dialog-scrollable">' +
                '  <div class="modal-content">' +
                '    <div class="modal-header">' +
                '      <h5 class="modal-title" id="compliance-modal-title"></h5>' +
                '      <button type="button" class="btn-close" data-bs-dismiss="modal"></button>' +
                '    </div>' +
                '    <div class="modal-body" id="compliance-modal-body" style="font-size:13px"></div>' +
                '  </div>' +
                '</div>';
            document.body.appendChild(modal);
        }

        var title = document.getElementById("compliance-modal-title");
        var body = document.getElementById("compliance-modal-body");

        title.textContent = "Stock Compliance: " + (r.file || "");

        var html = '<div style="margin-bottom:12px;color:var(--ps-text-muted);font-size:12px">' +
            r.dimensions + ' &middot; ' + r.megapixels + ' MP &middot; ' +
            r.keyword_count + ' keywords &middot; ' + r.format.toUpperCase() +
            ' &middot; ' + r.color_space + '</div>';

        var agencies = r.agencies || {};
        for (var sname in agencies) {
            var a = agencies[sname];
            var statusColor = a.status === "PASS" ? "var(--ps-success)" : "var(--ps-danger)";
            html += '<div style="margin-bottom:10px">';
            html += '<div style="font-weight:600;margin-bottom:4px">' +
                '<span style="color:' + statusColor + '">' + escapeHtml(a.status) + '</span> ' +
                escapeHtml(sname) + '</div>';

            if (a.issues && a.issues.length > 0) {
                a.issues.forEach(function(issue) {
                    html += '<div style="color:var(--ps-danger);padding-left:12px;font-size:12px">' +
                        '<i class="bi bi-x-circle-fill"></i> ' + escapeHtml(issue) + '</div>';
                });
            }
            if (a.warnings && a.warnings.length > 0) {
                a.warnings.forEach(function(warn) {
                    html += '<div style="color:var(--ps-warning);padding-left:12px;font-size:12px">' +
                        '<i class="bi bi-exclamation-triangle-fill"></i> ' + escapeHtml(warn) + '</div>';
                });
            }
            if ((!a.issues || a.issues.length === 0) && (!a.warnings || a.warnings.length === 0)) {
                html += '<div style="color:var(--ps-success);padding-left:12px;font-size:12px">' +
                    '<i class="bi bi-check-circle-fill"></i> All checks passed</div>';
            }

            html += '</div>';
        }

        body.innerHTML = html;

        var bsModal = bootstrap.Modal.getOrCreateInstance(modal);
        bsModal.show();
    }

    // ---- Author Profile Management (Copyright / Creator step) ----

    var mcProfileSelect = document.getElementById("mc-profile-select");
    var mcProfilePreview = document.getElementById("mc-profile-preview");
    var mcProfileStatus = document.getElementById("mc-profile-status");
    var btnMcSave = document.getElementById("btn-mc-save-profile");
    var btnMcDelete = document.getElementById("btn-mc-delete-profile");
    var _mcProfiles = [];
    var _mcProfilesLoaded = false;

    // Field name -> form input name mapping
    var MC_FIELDS = ["author", "copyright", "email", "website", "credit", "source"];

    function _mcGetField(field) {
        var el = document.querySelector('[name="mc_' + field + '"]');
        return el ? el.value.trim() : "";
    }

    function _mcSetField(field, val) {
        var el = document.querySelector('[name="mc_' + field + '"]');
        if (el) el.value = val || "";
    }

    function _mcLoadProfiles() {
        fetch("/api/author_profiles")
            .then(function(res) { return res.json(); })
            .then(function(data) {
                _mcProfiles = data.profiles || [];
                _mcProfilesLoaded = true;
                _mcRenderSelect();
            })
            .catch(function() {});
    }

    function _mcRenderSelect() {
        if (!mcProfileSelect) return;
        var curVal = mcProfileSelect.value;
        mcProfileSelect.innerHTML = '<option value="">(none — enter manually)</option>';
        _mcProfiles.forEach(function(p) {
            var opt = document.createElement("option");
            opt.value = p.profile_name;
            var label = p.profile_name;
            var extras = [];
            if (p.email) extras.push(p.email);
            if (p.website) extras.push(p.website);
            if (extras.length) label += " — " + extras.join(" · ");
            opt.textContent = label;
            mcProfileSelect.appendChild(opt);
        });
        // Restore selection if still valid
        for (var i = 0; i < mcProfileSelect.options.length; i++) {
            if (mcProfileSelect.options[i].value === curVal) {
                mcProfileSelect.value = curVal;
                break;
            }
        }
        _mcUpdatePreviewAndDelete();
    }

    function _mcUpdatePreviewAndDelete() {
        var sel = mcProfileSelect ? mcProfileSelect.value : "";
        if (btnMcDelete) btnMcDelete.style.display = sel ? "" : "none";

        if (!mcProfilePreview) return;
        if (!sel) {
            mcProfilePreview.style.display = "none";
            return;
        }

        var p = _mcProfiles.find(function(x) { return x.profile_name === sel; });
        if (!p) {
            mcProfilePreview.style.display = "none";
            return;
        }

        var parts = [];
        if (p.author) parts.push("<b>Author:</b> " + escapeHtml(p.author));
        if (p.copyright) parts.push("<b>Copyright:</b> " + escapeHtml(p.copyright));
        if (p.email) parts.push("<b>Email:</b> " + escapeHtml(p.email));
        if (p.website) parts.push("<b>Web:</b> " + escapeHtml(p.website));
        if (p.credit) parts.push("<b>Credit:</b> " + escapeHtml(p.credit));
        if (p.source) parts.push("<b>Source:</b> " + escapeHtml(p.source));

        mcProfilePreview.innerHTML = parts.join(" &nbsp;·&nbsp; ");
        mcProfilePreview.style.display = parts.length ? "" : "none";
    }

    // When a profile is selected from the dropdown, populate the fields
    if (mcProfileSelect) {
        mcProfileSelect.addEventListener("change", function() {
            var sel = mcProfileSelect.value;
            _mcUpdatePreviewAndDelete();

            if (!sel) return; // "(none)" selected — leave fields as-is

            var p = _mcProfiles.find(function(x) { return x.profile_name === sel; });
            if (!p) return;

            MC_FIELDS.forEach(function(f) {
                _mcSetField(f, p[f] || "");
            });
        });
    }

    // Save current fields as a profile
    if (btnMcSave) {
        btnMcSave.addEventListener("click", function() {
            var author = _mcGetField("author");
            if (!author) {
                if (mcProfileStatus) mcProfileStatus.innerHTML = '<span style="color:var(--ps-warning)">Enter an author name first</span>';
                return;
            }

            // Use author name as default profile name, let user confirm
            var profileName = mcProfileSelect && mcProfileSelect.value ? mcProfileSelect.value : author;
            var input = prompt("Save profile as:", profileName);
            if (!input) return;

            var body = { profile_name: input };
            MC_FIELDS.forEach(function(f) { body[f] = _mcGetField(f); });

            if (mcProfileStatus) mcProfileStatus.innerHTML = '<span class="text-muted">Saving...</span>';

            fetch("/api/author_profiles/save", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify(body),
            })
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) {
                    if (mcProfileStatus) mcProfileStatus.innerHTML = '<span style="color:var(--ps-danger)">' + escapeHtml(data.error) + '</span>';
                    return;
                }
                if (mcProfileStatus) mcProfileStatus.innerHTML = '<span style="color:var(--ps-success)"><i class="bi bi-check-circle"></i> Saved</span>';
                // Reload profiles and select the new one
                fetch("/api/author_profiles")
                    .then(function(res) { return res.json(); })
                    .then(function(data2) {
                        _mcProfiles = data2.profiles || [];
                        _mcRenderSelect();
                        if (mcProfileSelect) mcProfileSelect.value = input;
                        _mcUpdatePreviewAndDelete();
                    });
            })
            .catch(function() {
                if (mcProfileStatus) mcProfileStatus.innerHTML = '<span style="color:var(--ps-danger)">Save failed</span>';
            });
        });
    }

    // Delete selected profile
    if (btnMcDelete) {
        btnMcDelete.addEventListener("click", function() {
            var sel = mcProfileSelect ? mcProfileSelect.value : "";
            if (!sel) return;
            if (!confirm('Delete author profile "' + sel + '"?')) return;

            var safeName = sel.replace(/[^a-zA-Z0-9_\-]/g, '_');

            fetch("/api/author_profiles/" + encodeURIComponent(safeName), { method: "DELETE" })
                .then(function(res) { return res.json(); })
                .then(function(data) {
                    if (data.ok) {
                        if (mcProfileStatus) mcProfileStatus.innerHTML = '<span style="color:var(--ps-success)"><i class="bi bi-check-circle"></i> Deleted</span>';
                        mcProfileSelect.value = "";
                        _mcLoadProfiles();
                    }
                })
                .catch(function() {});
        });
    }

    // Auto-fill copyright when author is typed and copyright is empty or was auto-filled
    var _mcAuthorEl = document.querySelector('[name="mc_author"]');
    var _mcCopyrightEl = document.querySelector('[name="mc_copyright"]');
    var _mcCopyrightAutoFilled = false;
    if (_mcAuthorEl && _mcCopyrightEl) {
        _mcAuthorEl.addEventListener("input", function() {
            var name = _mcAuthorEl.value.trim();
            var cur = _mcCopyrightEl.value.trim();
            // Auto-fill only if copyright is empty or was previously auto-filled
            if (!cur || _mcCopyrightAutoFilled) {
                _mcCopyrightEl.value = name ? "\u00A9 %Y " + name : "";
                _mcCopyrightAutoFilled = !!name;
            }
        });
        // Reset auto-fill flag if user manually edits copyright
        _mcCopyrightEl.addEventListener("input", function() {
            _mcCopyrightAutoFilled = false;
        });
    }

    // Auto-load profiles when the Copyright/Creator step is first clicked
    var mcStepEl = document.querySelector('.sidebar-step[data-step="mcopy"]');
    if (mcStepEl) {
        mcStepEl.addEventListener("click", function() {
            if (!_mcProfilesLoaded) _mcLoadProfiles();
        });
    }

    // ---- Photofolders Equipment Editor ----

    var pfCategoriesEditor = document.getElementById("pf-categories-editor");
    var pfProcessedInput = document.getElementById("pf-processed-subfolders");
    var pfConfigPathInput = document.getElementById("pf-config-path");
    var pfConfigStatus = document.getElementById("pf-config-status");
    var pfLoadBtn = document.getElementById("btn-pf-load-config");
    var pfSaveBtn = document.getElementById("btn-pf-save-config");
    var pfAddCatBtn = document.getElementById("btn-pf-add-category");

    function _pfRenderCategories(categories) {
        if (!pfCategoriesEditor) return;
        pfCategoriesEditor.innerHTML = "";

        categories.forEach(function(cat, idx) {
            var card = document.createElement("div");
            card.className = "pf-category-card";
            card.style.cssText = "border:1px solid var(--ps-border);border-radius:var(--ps-radius-md);padding:8px 10px;margin-bottom:6px;position:relative";

            card.innerHTML =
                '<div class="d-flex gap-2 mb-1 align-items-center">' +
                '  <div style="flex:1"><label class="form-label" style="font-size:10px;margin:0">Category ID</label>' +
                '  <input type="text" class="form-control form-control-sm pf-cat-id" value="' + escapeHtml(cat.id || "") + '" placeholder="e.g. photo_cameras" style="font-size:11px"></div>' +
                '  <div style="flex:1"><label class="form-label" style="font-size:10px;margin:0">Folder Name</label>' +
                '  <input type="text" class="form-control form-control-sm pf-cat-path" value="' + escapeHtml(cat.path || "") + '" placeholder="e.g. photo_cameras" style="font-size:11px"></div>' +
                '  <button type="button" class="btn btn-sm pf-remove-cat" title="Remove category" style="color:var(--ps-danger);align-self:flex-end;padding:4px 6px"><i class="bi bi-trash"></i></button>' +
                '</div>' +
                '<div class="mb-1"><label class="form-label" style="font-size:10px;margin:0">Equipment <span class="field-help">(semicolon-separated)</span></label>' +
                '<input type="text" class="form-control form-control-sm pf-cat-equip" value="' + escapeHtml(cat.equipment || "") + '" placeholder="e.g. X-T3;Z9;D750" style="font-size:11px"></div>' +
                '<div><label class="form-label" style="font-size:10px;margin:0">Subfolders <span class="field-help">(semicolon-separated)</span></label>' +
                '<input type="text" class="form-control form-control-sm pf-cat-subs" value="' + escapeHtml(cat.subfolders || "") + '" placeholder="e.g. photos;photos/jpg;photos/raw;videos" style="font-size:11px"></div>';

            card.querySelector(".pf-remove-cat").addEventListener("click", function() {
                card.remove();
            });

            pfCategoriesEditor.appendChild(card);
        });
    }

    function _pfCollectCategories() {
        var categories = [];
        if (!pfCategoriesEditor) return categories;
        pfCategoriesEditor.querySelectorAll(".pf-category-card").forEach(function(card) {
            var id = card.querySelector(".pf-cat-id").value.trim();
            if (!id) return;
            categories.push({
                id: id,
                path: card.querySelector(".pf-cat-path").value.trim() || id,
                equipment: card.querySelector(".pf-cat-equip").value.trim(),
                subfolders: card.querySelector(".pf-cat-subs").value.trim(),
            });
        });
        return categories;
    }

    // Load config from file
    if (pfLoadBtn) {
        pfLoadBtn.addEventListener("click", function() {
            var configPath = pfConfigPathInput ? pfConfigPathInput.value.trim() : "";
            var url = "/api/photofolders/config";
            if (configPath) url += "?path=" + encodeURIComponent(configPath);

            pfConfigStatus.innerHTML = '<span class="text-muted">Loading...</span>';

            fetch(url)
                .then(function(res) { return res.json(); })
                .then(function(data) {
                    if (data.error) {
                        pfConfigStatus.innerHTML = '<span style="color:var(--ps-danger)">' + escapeHtml(data.error) + '</span>';
                        return;
                    }
                    _pfRenderCategories(data.categories || []);
                    if (pfProcessedInput) pfProcessedInput.value = data.processed_subfolders || "";
                    if (pfConfigPathInput && data.config_path) pfConfigPathInput.value = data.config_path;
                    pfConfigStatus.innerHTML = '<span style="color:var(--ps-success)"><i class="bi bi-check-circle"></i> Loaded ' + (data.categories || []).length + ' categories</span>';
                })
                .catch(function() {
                    pfConfigStatus.innerHTML = '<span style="color:var(--ps-danger)">Failed to load config</span>';
                });
        });
    }

    // Save config to file
    if (pfSaveBtn) {
        pfSaveBtn.addEventListener("click", function() {
            var configPath = pfConfigPathInput ? pfConfigPathInput.value.trim() : "";
            if (!configPath) {
                pfConfigStatus.innerHTML = '<span style="color:var(--ps-warning)">Enter a config file path</span>';
                return;
            }

            var body = {
                config_path: configPath,
                categories: _pfCollectCategories(),
                processed_subfolders: pfProcessedInput ? pfProcessedInput.value.trim() : "",
            };

            pfConfigStatus.innerHTML = '<span class="text-muted">Saving...</span>';

            fetch("/api/photofolders/config/save", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify(body),
            })
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.error) {
                    pfConfigStatus.innerHTML = '<span style="color:var(--ps-danger)">' + escapeHtml(data.error) + '</span>';
                    return;
                }
                pfConfigStatus.innerHTML = '<span style="color:var(--ps-success)"><i class="bi bi-check-circle"></i> Saved</span>';
            })
            .catch(function() {
                pfConfigStatus.innerHTML = '<span style="color:var(--ps-danger)">Save failed</span>';
            });
        });
    }

    // Add new empty category
    if (pfAddCatBtn) {
        pfAddCatBtn.addEventListener("click", function() {
            _pfRenderCategories(_pfCollectCategories().concat([{
                id: "", path: "", equipment: "", subfolders: "photos;photos/jpg;photos/raw;videos;videos/original"
            }]));
        });
    }

    // Auto-load default config when the step is first clicked
    var pfStepEl = document.querySelector('.sidebar-step[data-step="pf"]');
    var pfConfigLoaded = false;
    if (pfStepEl) {
        pfStepEl.addEventListener("click", function() {
            if (!pfConfigLoaded && pfCategoriesEditor && pfCategoriesEditor.children.length === 0) {
                pfConfigLoaded = true;
                if (pfLoadBtn) pfLoadBtn.click();
            }
        });
    }

    // ---- AI Search ----

    var aiSearchQuery = document.getElementById("ai-search-query");
    var aiSearchBtn = document.getElementById("btn-ai-search");
    var aiSearchCancel = document.getElementById("btn-ai-search-cancel");
    var aiSearchStatus = document.getElementById("ai-search-status");
    var aiSearchResults = document.getElementById("ai-search-results");
    var aiSearchResultsHeader = document.getElementById("ai-search-results-header");
    var aiSearchResultsGrid = document.getElementById("ai-search-results-grid");
    var aiSearchResultsPagination = document.getElementById("ai-search-results-pagination");
    var aiSearchNoCatalog = document.getElementById("ai-search-no-catalog");
    var aiSearchControls = document.getElementById("ai-search-controls");
    var aisModelSelect = document.getElementById("ais-model-select");
    var aisPromptSelect = document.getElementById("ais-prompt-select");
    var aisPromptText = document.getElementById("ais-prompt-text");
    var aisPromptPreviewWrap = document.getElementById("ais-prompt-preview-wrap");
    var aisTogglePrompt = document.getElementById("ais-toggle-prompt");
    var _aiSearchResultFiles = [];
    var _aiSearchAbort = null;

    if (aisTogglePrompt) {
        aisTogglePrompt.addEventListener("click", function(e) {
            e.preventDefault();
            if (aisPromptPreviewWrap.style.display === "none") {
                aisPromptPreviewWrap.style.display = "";
                aisTogglePrompt.textContent = "hide prompt";
            } else {
                aisPromptPreviewWrap.style.display = "none";
                aisTogglePrompt.textContent = "show prompt";
            }
        });
    }

    var tabAiSearch = document.getElementById("tab-ai-search");
    if (tabAiSearch) {
        tabAiSearch.addEventListener("shown.bs.tab", function() {
            fetchPrompts("ai_search");
            fetchOllamaModels();
            _aiSearchCheckCatalog();
        });
    }

    if (aisPromptSelect) {
        aisPromptSelect.addEventListener("change", function() {
            updatePromptText("ai_search");
        });
    }

    function _aiSearchCheckCatalog() {
        var dir = document.getElementById("search-dir") ? document.getElementById("search-dir").value.trim() : "";
        if (!dir) dir = photoDirInput ? photoDirInput.value.trim() : "";
        if (!dir) {
            aiSearchNoCatalog.style.display = "";
            aiSearchControls.style.display = "none";
            return;
        }
        fetch("/api/catalog/status?path=" + encodeURIComponent(dir))
            .then(function(res) { return res.json(); })
            .then(function(data) {
                if (data.exists) {
                    aiSearchNoCatalog.style.display = "none";
                    aiSearchControls.style.display = "";
                } else {
                    aiSearchNoCatalog.style.display = "";
                    aiSearchControls.style.display = "none";
                }
            })
            .catch(function() {
                aiSearchNoCatalog.style.display = "";
                aiSearchControls.style.display = "none";
            });
    }

    var searchDirEl = document.getElementById("search-dir");
    if (searchDirEl) {
        searchDirEl.addEventListener("change", function() {
            _aiSearchCheckCatalog();
        });
    }

    // Launch AI search — single request, LLM generates keywords then SQL searches catalog
    if (aiSearchBtn) {
        aiSearchBtn.addEventListener("click", function() {
            var query = aiSearchQuery ? aiSearchQuery.value.trim() : "";
            if (!query) {
                aiSearchStatus.innerHTML = '<span style="color:var(--ps-warning)">Enter a search description</span>';
                return;
            }

            var dir = searchDirEl ? searchDirEl.value.trim() : "";
            if (!dir) dir = photoDirInput ? photoDirInput.value.trim() : "";
            if (!dir) {
                aiSearchStatus.innerHTML = '<span style="color:var(--ps-warning)">No directory specified</span>';
                return;
            }

            var model = aisModelSelect ? aisModelSelect.value : "";
            if (!model) {
                aiSearchStatus.innerHTML = '<span style="color:var(--ps-warning)">Select an Ollama model</span>';
                return;
            }

            var promptId = aisPromptSelect ? aisPromptSelect.value : "1";
            var promptText = "";
            if (aisPromptText && !aisPromptText.readOnly) {
                promptText = aisPromptText.value.trim();
            }

            aiSearchBtn.style.display = "none";
            aiSearchCancel.style.display = "";
            aiSearchStatus.innerHTML = '<span class="text-muted"><i class="bi bi-arrow-repeat spin"></i> Generating keywords &amp; searching catalog...</span>';
            aiSearchResults.style.display = "none";
            aiSearchResultsGrid.innerHTML = "";
            aiSearchResultsPagination.innerHTML = "";

            var controller = new AbortController();
            _aiSearchAbort = controller;

            fetch("/api/ai_search", {
                method: "POST",
                headers: {"Content-Type": "application/json"},
                body: JSON.stringify({
                    path: dir,
                    query: query,
                    model: model,
                    prompt_id: parseInt(promptId, 10),
                    prompt_text: promptText,
                }),
                signal: controller.signal,
            })
            .then(function(res) { return res.json(); })
            .then(function(data) {
                aiSearchBtn.style.display = "";
                aiSearchCancel.style.display = "none";
                _aiSearchAbort = null;

                if (data.error) {
                    aiSearchStatus.innerHTML = '<span style="color:var(--ps-danger)">' + escapeHtml(data.error) + '</span>';
                    return;
                }

                var results = data.results || [];
                var keywords = data.keywords || [];

                if (results.length === 0) {
                    aiSearchStatus.innerHTML = '<span style="color:var(--ps-text-muted)">No matches found</span>' +
                        (keywords.length ? '<br><span style="font-size:10px;color:var(--ps-text-dim)">Keywords used: ' + escapeHtml(keywords.join(", ")) + '</span>' : '');
                    aiSearchResults.style.display = "none";
                    return;
                }

                aiSearchStatus.innerHTML =
                    '<span style="color:var(--ps-success)"><i class="bi bi-check-circle"></i> ' +
                    results.length + ' match' + (results.length !== 1 ? 'es' : '') + '</span>' +
                    '<br><span style="font-size:10px;color:var(--ps-text-dim)">Keywords: ' + escapeHtml(keywords.join(", ")) + '</span>';

                _aiSearchResultFiles = results;
                _renderAiSearchResults(results, 1);
            })
            .catch(function(err) {
                _aiSearchAbort = null;
                aiSearchBtn.style.display = "";
                aiSearchCancel.style.display = "none";
                if (err.name !== "AbortError") {
                    aiSearchStatus.innerHTML = '<span style="color:var(--ps-danger)">Request failed</span>';
                }
            });
        });
    }

    if (aiSearchQuery) {
        aiSearchQuery.addEventListener("keydown", function(e) {
            if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                if (aiSearchBtn && aiSearchBtn.style.display !== "none") {
                    aiSearchBtn.click();
                }
            }
        });
    }

    if (aiSearchCancel) {
        aiSearchCancel.addEventListener("click", function() {
            if (_aiSearchAbort) {
                _aiSearchAbort.abort();
                _aiSearchAbort = null;
            }
            aiSearchBtn.style.display = "";
            aiSearchCancel.style.display = "none";
            aiSearchStatus.innerHTML = '<span style="color:var(--ps-text-muted)">Cancelled</span>';
        });
    }

    function _renderAiSearchResults(results, page) {
        var perPage = 50;
        var totalPages = Math.max(1, Math.ceil(results.length / perPage));
        page = Math.max(1, Math.min(page, totalPages));

        var start = (page - 1) * perPage;
        var pageResults = results.slice(start, start + perPage);

        aiSearchResultsHeader.textContent =
            results.length + " match" + (results.length !== 1 ? "es" : "") +
            " (page " + page + " of " + totalPages + ")";

        aiSearchResultsGrid.innerHTML = "";

        pageResults.forEach(function(r, idx) {
            var card = document.createElement("div");
            card.className = "search-result-card";
            card.style.cursor = "pointer";

            var globalIdx = start + idx;
            card.addEventListener("click", function() {
                _openAiSearchPreview(globalIdx);
            });

            var img = document.createElement("img");
            img.loading = "eager";
            img.src = "/api/thumbnail?path=" + encodeURIComponent(r.file_path) + "&size=200";
            img.alt = r.file || "";
            card.appendChild(img);

            var meta = document.createElement("div");
            meta.className = "search-result-meta";

            var fn = document.createElement("div");
            fn.className = "search-result-filename";
            fn.textContent = r.file || "";
            meta.appendChild(fn);

            // Relevance score + matched keywords count
            var relDiv = document.createElement("div");
            relDiv.className = "search-result-field";
            var relScore = r.relevance || 0;
            var matchCount = r.matched_keywords || 0;
            var relColor = relScore >= 8 ? "var(--ps-success)" :
                           relScore >= 5 ? "var(--ps-accent)" : "var(--ps-text-muted)";
            relDiv.innerHTML = '<span style="color:' + relColor + ';font-weight:600">' +
                relScore + '/10</span> <span style="color:var(--ps-text-dim)">(' + matchCount + ' keywords matched)</span>';
            meta.appendChild(relDiv);

            // Show headline/caption snippet if available
            var snippet = r.headline || r.caption || r.image_description || r.user_comment || "";
            if (snippet) {
                var snipDiv = document.createElement("div");
                snipDiv.className = "search-result-field";
                snipDiv.style.fontSize = "10px";
                snipDiv.style.color = "var(--ps-text-muted)";
                snipDiv.textContent = snippet.length > 120 ? snippet.substring(0, 120) + "..." : snippet;
                meta.appendChild(snipDiv);
            }

            card.appendChild(meta);
            aiSearchResultsGrid.appendChild(card);
        });

        aiSearchResultsPagination.innerHTML = "";
        if (totalPages > 1) {
            if (page > 1) {
                var prevBtn = document.createElement("button");
                prevBtn.className = "btn btn-sm btn-photoshell";
                prevBtn.textContent = "Previous";
                prevBtn.addEventListener("click", function() { _renderAiSearchResults(results, page - 1); });
                aiSearchResultsPagination.appendChild(prevBtn);
            }
            var pageInfo = document.createElement("span");
            pageInfo.className = "field-help";
            pageInfo.textContent = "Page " + page + " of " + totalPages;
            pageInfo.style.alignSelf = "center";
            aiSearchResultsPagination.appendChild(pageInfo);
            if (page < totalPages) {
                var nextBtn = document.createElement("button");
                nextBtn.className = "btn btn-sm btn-photoshell";
                nextBtn.textContent = "Next";
                nextBtn.addEventListener("click", function() { _renderAiSearchResults(results, page + 1); });
                aiSearchResultsPagination.appendChild(nextBtn);
            }
        }

        aiSearchResults.style.display = "";
    }

    function _openAiSearchPreview(idx) {
        if (idx < 0 || idx >= _aiSearchResultFiles.length) return;
        var r = _aiSearchResultFiles[idx];
        var filePath = r.file_path;
        var fileName = r.file || filePath.split("/").pop();

        var modal = document.getElementById("photoPreviewModal");
        var title = document.getElementById("photo-preview-title");
        var img = document.getElementById("photo-preview-img");
        var footer = document.getElementById("photo-preview-footer");

        if (title) title.textContent = fileName;
        if (img) {
            img.style.display = "none";
            img.onload = function() { img.style.display = ""; };
            img.src = "/api/thumbnail?path=" + encodeURIComponent(filePath) + "&size=1600";
            img.dataset.fullPath = filePath;
            img.style.transform = "";
            img.style.maxHeight = "";
            img.style.maxWidth = "";
        }

        if (footer) {
            var footerParts = ['<span style="color:var(--ps-text-dim)">"' + escapeHtml(filePath) + '"</span>'];
            if (r.relevance) footerParts.push('<span style="color:var(--ps-accent);font-weight:600">Score: ' + r.relevance + '/10</span>');
            if (r.headline) footerParts.push(escapeHtml(r.headline));
            if (r.caption) footerParts.push(escapeHtml(r.caption));
            if (r.keywords) footerParts.push('<span style="font-size:11px">' + escapeHtml(r.keywords) + '</span>');
            footer.innerHTML = footerParts.join(' &nbsp;·&nbsp; ');
        }

        var bsModal = bootstrap.Modal.getOrCreateInstance(modal);
        bsModal.show();
    }

    // ---- Keyboard shortcuts ----

    document.addEventListener("keydown", function(e) {
        // Don't fire shortcuts when typing in inputs/textareas
        var tag = document.activeElement ? document.activeElement.tagName : "";
        if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;

        if (e.key === "r" || e.key === "R") {
            e.preventDefault();
            if (!btnRun.disabled) btnRun.click();
        } else if (e.key === "Escape") {
            e.preventDefault();
            if (btnCancel.style.display !== "none") btnCancel.click();
        } else if (e.key === "/") {
            e.preventDefault();
            focusFolderInput();
        } else if (e.key === "v" || e.key === "V") {
            e.preventDefault();
            if (btnValidateWf) btnValidateWf.click();
        } else if (e.key === "?") {
            e.preventDefault();
            openDocsModal("web_ui_help");
        }
    });

    // ---- Bridge for the workspace modules (static/js/main.js) ----
    // This script announces what happens as DOM events ("ps:folder",
    // "ps:job-started", "ps:job-finished", "ps:folder-menu"); the modules
    // call back into it through window.PS_LEGACY.

    function psEmit(name, detail) {
        document.dispatchEvent(new CustomEvent(name, {detail: detail || {}}));
    }

    // The folder input lives in the header's folder menu: open it first.
    function focusFolderInput() {
        psEmit("ps:folder-menu", {open: true});
        setTimeout(function() { photoDirInput.focus(); photoDirInput.select(); }, 0);
    }

    function openFolder(path) {
        photoDirInput.value = path;
        clearTimeout(validateTimer);
        validateFolder(path);
    }

    window.PS_LEGACY = {
        openFolder: openFolder,
        currentFolder: function() { return lastResolvedPath; },
        startPipeline: startPipeline,
        attachToJob: attachToJob,
        refreshRuns: refreshRuns,
        setRunsOpen: setRunsOpen,
        collectFormData: collectFormData,
        showToast: showToast,
        stepCount: function() { return selectionOrder.length; },
        activeStep: function() { return activeStepKey; },
        closeInspector: closeInspector,
        showStep: function(key) {
            var el = document.querySelector('.sidebar-step[data-step="' + key + '"]');
            if (el && activeStepKey !== key) el.click();
        },
        openPhotoPreview: function(paths, index) {
            window._searchFiles = paths.slice();
            openPhotoPreview(index || 0);
        },
    };
    window.dispatchEvent(new Event("ps-legacy-ready"));
});
