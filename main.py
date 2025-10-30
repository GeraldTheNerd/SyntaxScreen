import webview
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont, filedialog, simpledialog, messagebox
import os
import sys
import json
import subprocess
import threading
from PIL import Image, ImageTk
import datetime


# --- Configuration ---
CONFIG_FILE = "config.json"


def resource_path(relative_path):
    """ Get absolute path to resource, works for dev and for PyInstaller """
    try:
        # PyInstaller creates a temp folder and stores path in _MEIPASS
        base_path = sys._MEIPASS
    except Exception:
        # For a regular Python script, use the script's directory
        base_path = os.path.abspath(".")

    return os.path.join(base_path, relative_path)


# --- Event Handlers for Webview ---
# These are defined globally so we can reliably add/remove them from window events.
def _on_pywebview_ready(window):
    """Injects a JS script for Ctrl+R/Cmd+R page reloads."""
    # Setup a callback to inject JS after the webview starts. This JS listens for
    # Ctrl+R (Windows/Linux) and Cmd+R (macOS) and calls location.reload().
    js = """
        (function(){
            try {
                if (window.__pywebview_reload_bound) return;
                window.__pywebview_reload_bound = true;
                window.addEventListener('keydown', function(e) {
                    var isMac = navigator.platform.toUpperCase().indexOf('MAC') >= 0;
                    var reloadKey = isMac ? (e.metaKey && e.key === 'r') : (e.ctrlKey && e.key === 'r');
                    if (reloadKey) {
                        e.preventDefault();
                        try { location.reload(); } catch(err) { console.warn('Reload failed', err); }
                    }
                }, true);
            } catch(ex) { console.error(ex); }
        })();
        """
    try:
        # Evaluate JS in the window context
        window.evaluate_js(js)
    except Exception:
        # Some backends may not expose evaluate_js synchronously; ignore failure
        pass

def _on_pywebview_loaded(window, device_label):
    """Injects device-specific overlays (notch, island) into the loaded page."""
    overlay_html = ""
    overlay_css = ""
    
    try:
        if device_label and (("iPhone 14" in device_label and "Pro" in device_label) or "iPhone 15" in device_label):
            overlay_html = '<div id="pywebview-overlay-island"></div>'
            overlay_css = """
            #pywebview-overlay-island {
                position: fixed;
                top: 11px; /* Approximate vertical position */
                left: 50%;
                transform: translateX(-50%);
                width: 125px; /* Approximate width */
                height: 37px; /* Approximate height */
                background-color: black;
                border-radius: 37px; /* Fully rounded */
                z-index: 999999;
                pointer-events: none; /* So it doesn't block clicks */
            }
            """
        elif device_label and "iPhone 14" in device_label and "Pro" not in device_label:
            overlay_html = '<div id="pywebview-overlay-notch"></div>'
            overlay_css = """
            #pywebview-overlay-notch {
                position: fixed; top: 0; left: 50%;
                transform: translateX(-50%);
                width: 150px; /* Approximate width */
                height: 30px; /* Approximate height */
                background-color: black;
                z-index: 999999;
                pointer-events: none; /* So it doesn't block clicks */
            }
            """
        
        if overlay_html:
            # Create a script to inject the HTML and CSS
            # We extract the ID in Python and pass it cleanly to JS.
            element_id = overlay_html.split('"')[1]
            # Process CSS to be a single line for safe JS injection
            # We also escape single quotes to be safe inside a JS string literal
            safe_css = overlay_css.replace('\n', ' ').replace("'", "\\'")
            # This is more robust against Content Security Policies (CSP) that block innerHTML.
            injection_script = f"""
            function injectOverlay(elementId, cssContent) {{
                // Check if overlay already exists
                if (document.getElementById('pywebview-overlay-container')) return;

                var overlay = document.createElement('div');
                overlay.id = 'pywebview-overlay-container';
                var style = document.createElement('style');

                var deviceElement = document.createElement('div');
                deviceElement.id = elementId;
                overlay.appendChild(deviceElement);

                style.textContent = cssContent;

                document.head.appendChild(style);
                document.body.appendChild(overlay);
            }}

            // Run the injection function after the DOM is fully loaded
            if (document.readyState === 'loading') {{
                window.addEventListener('DOMContentLoaded', () => injectOverlay('{element_id}', '{safe_css}'));
            }} else {{
                injectOverlay('{element_id}', '{safe_css}');
            }}
            """
            window.evaluate_js(injection_script)
    except Exception as e:
        print(f"Error during JS injection: {e}")


def setup_window_events(window, device_label=None):
    """
    Attaches necessary event handlers (on_ready, on_loaded) to a webview window object.
    This is used for injecting reload shortcuts and device overlays.
    """
    # Create a partial function to pass the device_label to the loaded handler
    from functools import partial
    loaded_handler = partial(_on_pywebview_loaded, device_label=device_label)
    ready_handler = _on_pywebview_ready # This handler doesn't need extra args, pywebview provides the window

    # To prevent duplicate handlers, we must remove the old ones before adding new ones.
    # We store the handlers on the window object itself to keep track of them.
    if hasattr(window, '_custom_ready_handler'):
        window.events.ready -= window._custom_ready_handler
    if hasattr(window, '_custom_loaded_handler'):
        window.events.loaded -= window._custom_loaded_handler

    # Check if 'ready' event exists before subscribing
    if hasattr(window.events, 'ready'):
        window.events.ready += ready_handler
        window._custom_ready_handler = ready_handler
    else:
        print("WARNING: 'ready' event not found on window.events. Reload shortcut may not work.")

    # Check if 'loaded' event exists before subscribing
    if hasattr(window.events, 'loaded'):
        window.events.loaded += loaded_handler
        window._custom_loaded_handler = loaded_handler
    else:
        print("WARNING: 'loaded' event not found on window.events. Overlays may not work.")

current_webview_window = None
current_window_is_resizable = None
def get_input():
    website_url = url_var.get()
    thephone = phone_var.get()

    # Lookup device by the label (Combobox values are device labels)
    min_size = devices.get(thephone) # This now correctly accesses the global devices dict


    # If the device is 'Resizable' (None), open a resizable webview. Otherwise fixed size and not resizable.
    new_resizable_flag = min_size is None

    # If the user wants to close the panel, we launch a new process and exit.
    if not keep_panel_open_var.get():
        # We need to pass all the relevant options to the new process via command-line args.
        args = [sys.executable, sys.argv[0], '--launch-only', website_url, thephone]
        if debug_mode_var.get():
            args.append('--debug')
        subprocess.Popen(args)
        on_closing() # Gracefully close the current application
        return

    # Prepare the website URL (add scheme if missing)
    if website_url and not website_url.startswith(('http://', 'https://')):
        website_url = 'http://' + website_url

    global current_webview_window, current_window_is_resizable

    # If a window exists, check if we need to recreate it
    if current_webview_window:
        # If the resizable state changes, we must destroy and recreate the window
        if new_resizable_flag != current_window_is_resizable:
            if current_webview_window:
                current_webview_window.destroy()
            current_webview_window = None # Explicitly clear the reference
        else:
            # Re-attaching events is now handled by start_webview_and_setup or on re-launch
            # setup_window_events(current_webview_window, device_label=thephone)
            # If resizable state is the same, just update the existing window
            current_webview_window.load_url(website_url)
            if min_size:
                current_webview_window.resize(min_size[0], min_size[1])
            else:
                current_webview_window.resize(800, 600) # Default for resizable
            return # We are done, no need to create a new window

    # This block runs if it's the first window OR if the old one was destroyed
    if not current_webview_window:
        # If no window is open, create it. The main thread will then start it.
        width, height = min_size if min_size else (800, 600)
        title = f"SyntaxScreen - {thephone}" if thephone else "SyntaxScreen"
        current_webview_window = webview.create_window(
            title, url=website_url, width=width, height=height, resizable=new_resizable_flag
        )

        # Pass the new window and its info to the main loop's setup function
        start_event.info = {'window': current_webview_window, 'device_label': thephone}
        
        current_window_is_resizable = new_resizable_flag # Store the state

        # If this is the first window, signal the main thread to start the webview loop
        if not start_event.is_set():
            start_event.set()
        
        # After creating a window, check for feature support and update UI
        if not hasattr(current_webview_window, 'save_screenshot'):
            screenshot_button.state(['disabled'])

def on_closing():
    """Gracefully close pywebview windows when the Tkinter root is closed."""
    save_settings() # Save settings on exit
    global current_webview_window
    if current_webview_window: # Check if a window object exists
        current_webview_window.destroy()
    root.destroy()

def take_screenshot():
    """Saves a screenshot of the current webview window."""
    messagebox.showinfo("Coming Soon", "The screenshot feature is currently under development and will be available in a future update.")

def manage_devices():
    """Opens a Toplevel window to manage custom device presets."""
    manager = tk.Toplevel(root)
    manager.title("Manage Devices")
    manager.transient(root)
    manager.grab_set()

    listbox = tk.Listbox(manager, width=50, height=15)
    listbox.pack(padx=10, pady=10, fill='both', expand=True)

    def refresh_list():
        listbox.delete(0, tk.END)
        for name in devices:
            listbox.insert(tk.END, name)
        # Also refresh the main combobox
        phone_choice['values'] = list(devices.keys())

    def add_device():
        name = simpledialog.askstring("Add Device", "Device Name (e.g., My Phone):", parent=manager)
        if not name: return
        dims = simpledialog.askstring("Add Device", "Dimensions (width x height, e.g., 400x800):", parent=manager)
        if not dims or 'x' not in dims: return
        try:
            w, h = map(int, dims.split('x'))
            devices[name] = (w, h)
            refresh_list()
        except ValueError:
            messagebox.showerror("Error", "Invalid dimensions format.", parent=manager)

    def remove_device():
        selected = listbox.get(tk.ACTIVE)
        if not selected or selected == "Resizable":
            messagebox.showwarning("Warning", "Cannot remove this item.", parent=manager)
            return
        if messagebox.askyesno("Confirm", f"Are you sure you want to delete '{selected}'?", parent=manager):
            del devices[selected]
            refresh_list()

    btn_frame = ttk.Frame(manager)
    btn_frame.pack(pady=5, padx=10, fill='x')
    ttk.Button(btn_frame, text="Add", command=add_device).pack(side='left', expand=True, fill='x', padx=5)
    ttk.Button(btn_frame, text="Remove", command=remove_device).pack(side='left', expand=True, fill='x', padx=5)
    ttk.Button(btn_frame, text="Close", command=manager.destroy).pack(side='left', expand=True, fill='x', padx=5)

    refresh_list()

def create_ui():
    """Creates and configures the entire Tkinter UI."""
    global root, url_var, phone_var, dark_mode_var, debug_mode_var, is_rotated_var, phone_choice, screenshot_button

    root = tk.Tk()
    # This global is for the new "Keep panel open" checkbox
    global keep_panel_open_var
    root.title("SyntaxScreen")
    root.geometry("800x500")
    icon_image = Image.open(resource_path("icon.png"))
    icon_tk = ImageTk.PhotoImage(icon_image)
    root.iconphoto(True, icon_tk)

    def setup_style(root, style):
        # Try a clean theme; fallback if not available
        try:
            style.theme_use('clam')
        except Exception:
            pass

        # Configure fonts
        default_font = tkfont.nametofont("TkDefaultFont")
        default_font.configure(family='Segoe UI', size=10)
        heading_font = ('Segoe UI', 14, 'bold')
        sub_heading_font = ('Segoe UI', 11, 'bold')

        # Global window background
        root.configure(bg="#f8f9fa")

        # Style tweaks for widgets
        style.configure('TLabel', background="#ffffff", foreground="#212529")
        style.configure('Heading.TLabel', font=heading_font, background="#f8f9fa")
        style.configure('Sub.Heading.TLabel', font=sub_heading_font, background="#ffffff")
        style.configure('Card.TFrame', background="#ffffff")
        style.configure('TButton', font=('Segoe UI', 10), padding=(10, 8))
        style.configure('Accent.TButton', font=('Segoe UI', 11, 'bold'), background='#0d6efd', foreground='white')
        style.map('Accent.TButton', background=[('active', '#0b5ed7')])
        style.configure('TEntry', padding=8, fieldbackground='#ffffff')
        style.configure('Switch.TCheckbutton', padding=8)
        style.configure('TCombobox', padding=8, fieldbackground='#ffffff')

        return style

    # --- Styling setup -------------------------------------------------
    style = ttk.Style()
    setup_style(root, style)

    # Modern light palette
    LIGHT_COLORS = {
        'bg': '#f8f9fa',
        'fg': '#212529',
        'panel': '#ffffff', # The card background
        'preview_bg': '#ffffff', # The preview canvas background
        'card_bg': '#ffffff', # The device screen color in preview
        'outline': '#dee2e6', # A lighter outline
        'muted': '#6c757d',
        'accent': '#0d6efd', # A modern blue
        'card_shadow': '#e9ecef' # A more subtle shadow
    }

    DARK_COLORS = {
        'bg': '#212529',
        'fg': '#f8f9fa',
        'panel': '#343a40',
        'preview_bg': '#343a40',
        'card_bg': '#343a40',
        'outline': '#495057',
        'muted': '#adb5bd',
        'accent': '#0d6efd',
        'card_shadow': '#121212'
    }

    # Global variables that need to be shared between threads
    # These are now initialized within the UI thread
    dark_mode_var = tk.BooleanVar(value=False)
    debug_mode_var = tk.BooleanVar(value=False)
    is_rotated_var = tk.BooleanVar(value=False) # False = Portrait, True = Landscape

    # --- Main Title ---
    title_label = ttk.Label(root, text="SyntaxScreen")
    title_label.configure(style="Heading.TLabel")
    title_label.pack(pady=(20, 10))

    # Create a centered container for better spacing
    container = ttk.Frame(root, padding=(20, 0, 20, 20))
    container.pack(fill='both', expand=True)

    # Main layout: left = controls, right = preview
    main_frame = ttk.Frame(container, style='Card.TFrame')
    main_frame.pack(fill='both', expand=True)

    # Left column (controls)
    left_col = ttk.Frame(main_frame, style='Card.TFrame', padding=20)
    left_col.grid(row=0, column=0, sticky='nsew', padx=(0, 20))

    # Right column (preview)
    right_col = ttk.Frame(main_frame, style='Card.TFrame', padding=20)
    right_col.grid(row=0, column=1, sticky='nsew')

    main_frame.columnconfigure(0, weight=1, minsize=300)
    main_frame.columnconfigure(1, weight=1)

    # Create the input controls in left column
    label = ttk.Label(left_col, text="Test URL", style='Sub.Heading.TLabel')
    label.pack(anchor='w', pady=(0, 6))

    url_var = tk.StringVar()
    url_entry = ttk.Entry(left_col, textvariable=url_var)
    url_entry.pack(fill='x', pady=(0, 12))

    label2 = ttk.Label(left_col, text="Select Device", style='Sub.Heading.TLabel')
    label2.pack(anchor='w', pady=(0, 6))

    phone_options = list(devices.keys())
    phone_var = tk.StringVar()
    phone_choice = ttk.Combobox(left_col, values=phone_options, state="readonly", textvariable=phone_var)
    phone_choice.current(0) # Default to "Resizable"
    phone_choice.pack(fill='x', pady=(0, 12))

    def toggle_rotation():
        is_rotated_var.set(not is_rotated_var.get())

    # --- Action/Utility Buttons ---
    action_frame = ttk.Frame(left_col, style='Card.TFrame')
    action_frame.pack(fill='x', pady=(12, 0))
    action_frame.columnconfigure(0, weight=1)
    action_frame.columnconfigure(1, weight=1)

    rotate_button = ttk.Button(action_frame, text="Rotate Device", command=toggle_rotation)
    rotate_button.grid(row=0, column=0, sticky='ew', padx=(0, 5))
    screenshot_button = ttk.Button(action_frame, text="Screenshot (Soon)", command=take_screenshot)
    screenshot_button.grid(row=0, column=1, sticky='ew', padx=(5, 0))

    submit_button = ttk.Button(left_col, text="Launch Test", command=get_input, style='Accent.TButton')
    submit_button.pack(fill='x', pady=(12, 0))

    dark_mode_toggle = ttk.Checkbutton(left_col, text="Dark Mode", variable=dark_mode_var, style='Switch.TCheckbutton')
    dark_mode_toggle.pack(anchor='w', pady=(20, 0))

    debug_mode_toggle = ttk.Checkbutton(left_col, text="Enable Dev Tools", variable=debug_mode_var, style='Switch.TCheckbutton')
    debug_mode_toggle.pack(anchor='w', pady=(10, 0))

    keep_panel_open_var = tk.BooleanVar(value=True)
    keep_panel_toggle = ttk.Checkbutton(left_col, text="Keep panel open", variable=keep_panel_open_var, style='Switch.TCheckbutton')
    keep_panel_toggle.pack(anchor='w', pady=(10, 0))

    # --- Management Button ---
    manage_devices_button = ttk.Button(left_col, text="Manage Devices", command=manage_devices)
    manage_devices_button.pack(fill='x', pady=(20, 0))


    preview_title = ttk.Label(right_col, text="Live Preview", style="Sub.Heading.TLabel")
    preview_title.pack(anchor='w', pady=(0, 6))

    PREVIEW_W, PREVIEW_H = 350, 350
    preview_frame = ttk.Frame(right_col, style='Card.TFrame')
    preview_frame.pack(fill='both', expand=True)
    preview_canvas = tk.Canvas(preview_frame, width=PREVIEW_W, height=PREVIEW_H, bg=LIGHT_COLORS['preview_bg'], highlightthickness=0)
    preview_canvas.pack(pady=8)

    def update_preview(*args):
        preview_canvas.delete('all')
        thephone = phone_var.get()
        min_size = devices.get(thephone)
        colors = DARK_COLORS if dark_mode_var.get() else LIGHT_COLORS

        if min_size is None:
            rotate_button.state(['disabled'])
        else:
            rotate_button.state(['!disabled'])

        if min_size is None:
            preview_canvas.create_text(PREVIEW_W // 2, PREVIEW_H // 2, text='Resizable Window', font=('Segoe UI', 12), fill=colors['muted'])
            preview_canvas.create_text(PREVIEW_W // 2, PREVIEW_H - 14, text=f"Selection: {thephone}", font=(None, 9), fill=colors['fg'])
            return

        w, h = min_size if not is_rotated_var.get() else (min_size[1], min_size[0])
        scale = min(PREVIEW_W / w if w else 1, PREVIEW_H / h if h else 1, 1)
        rect_w, rect_h = max(2, int(w * scale)), max(2, int(h * scale))
        x0, y0 = (PREVIEW_W - rect_w) // 2, (PREVIEW_H - rect_h) // 2

        shadow_offset = 4
        preview_canvas.create_rectangle(x0 + shadow_offset, y0 + shadow_offset, x0 + rect_w + shadow_offset, y0 + rect_h + shadow_offset, fill=colors['card_shadow'], outline='')

        def create_rounded_rect(x1, y1, x2, y2, r, **kwargs):
            points = [x1 + r, y1, x1 + r, y1, x2 - r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y1 + r, x2, y2 - r, x2, y2 - r, x2, y2, x2 - r, y2, x2 - r, y2, x1 + r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y2 - r, x1, y1 + r, x1, y1 + r, x1, y1]
            preview_canvas.create_polygon(points, **kwargs, smooth=True)

        if "iPhone SE" in thephone:
            corner_radius = int(40 * scale)
            create_rounded_rect(x0, y0, x0 + rect_w, y0 + rect_h, corner_radius, fill=colors['card_bg'], outline=colors['outline'], width=1)
            preview_canvas.create_text(PREVIEW_W // 2, y0 - 16, text=f"Preview: {thephone}", font=('Segoe UI', 10), fill=colors['fg'])
            home_button_radius = int(12 * scale)
            home_button_y = y0 + rect_h + int(45 * scale)
            preview_canvas.create_oval(PREVIEW_W // 2 - home_button_radius, home_button_y - home_button_radius, PREVIEW_W // 2 + home_button_radius, home_button_y + home_button_radius, outline='#bbbbbb', width=1, fill=colors['card_bg'])
            earpiece_w, earpiece_h = int(30 * scale), int(4 * scale)
            earpiece_y = y0 - int(45 * scale)
            ex0 = PREVIEW_W // 2 - earpiece_w // 2
            preview_canvas.create_rectangle(ex0, earpiece_y - earpiece_h // 2, ex0 + earpiece_w, earpiece_y + earpiece_h // 2, fill='#444444', outline='')
            camera_radius = int(4 * scale)
            camera_x = PREVIEW_W // 2 - int(30 * scale)
            preview_canvas.create_oval(camera_x - camera_radius, earpiece_y - camera_radius, camera_x + camera_radius, earpiece_y + camera_radius, fill='#444444', outline='')
        elif ("iPhone 14" in thephone and "Pro" in thephone) or "iPhone 15" in thephone:
            preview_canvas.create_rectangle(x0, y0, x0 + rect_w, y0 + rect_h, fill=colors['card_bg'], outline=colors['outline'], width=1)
            preview_canvas.create_text(PREVIEW_W // 2, y0 - 16, text=f"Preview: {thephone}", font=('Segoe UI', 10), fill=colors['fg'])
            island_w, island_h = int(125 * scale), int(37 * scale)
            island_y_offset = int(12 * scale)
            ix0, iy0 = x0 + (rect_w - island_w) // 2, y0 + island_y_offset
            preview_canvas.create_oval(ix0, iy0, ix0 + island_w, iy0 + island_h, fill='black', outline='')
        elif "iPhone 14" in thephone and "Pro" not in thephone:
            preview_canvas.create_rectangle(x0, y0, x0 + rect_w, y0 + rect_h, fill=colors['card_bg'], outline=colors['outline'], width=1)
            preview_canvas.create_text(PREVIEW_W // 2, y0 - 16, text=f"Preview: {thephone}", font=('Segoe UI', 10), fill=colors['fg'])
            notch_w, notch_h = int(150 * scale), int(30 * scale)
            nx0 = x0 + (rect_w - notch_w) // 2
            preview_canvas.create_rectangle(nx0, y0, nx0 + notch_w, y0 + notch_h, fill='black', outline='')
        else:
            preview_canvas.create_rectangle(x0, y0, x0 + rect_w, y0 + rect_h, fill=colors['card_bg'], outline=colors['outline'], width=1)
            preview_canvas.create_text(PREVIEW_W // 2, y0 - 16, text=f"Preview: {thephone}", font=('Segoe UI', 10), fill=colors['fg'])

    def apply_theme(*args):
        is_dark = dark_mode_var.get()
        colors = DARK_COLORS if is_dark else LIGHT_COLORS
        root.configure(bg=colors['bg'])
        preview_canvas.configure(bg=colors['preview_bg'])
        style.configure('TLabel', background=colors['panel'], foreground=colors['fg'])
        style.configure('Heading.TLabel', background=colors['bg'], foreground=colors['fg'])
        style.configure('Sub.Heading.TLabel', background=colors['panel'], foreground=colors['fg'])
        style.configure('Card.TFrame', background=colors['panel'])
        style.configure('Switch.TCheckbutton', background=colors['panel'], foreground=colors['fg'])
        style.map('TCheckbutton', background=[('active', colors['panel'])], indicatorbackground=[('selected', colors['accent'])])
        update_preview()

    phone_var.trace_add('write', update_preview)
    url_var.trace_add('write', update_preview)
    root.bind('<Configure>', update_preview)
    dark_mode_var.trace_add('write', apply_theme)
    is_rotated_var.trace_add('write', update_preview)

    apply_theme()

    # Load settings after UI elements and variables are created
    load_settings()

    root.protocol("WM_DELETE_WINDOW", on_closing)
    root.mainloop()

def save_settings():
    """Saves current settings and devices to a JSON file."""
    if not root: return  # UI not initialized
    try:
        settings = {
            'last_url': url_var.get(),
            'last_device': phone_var.get(),
            'dark_mode': dark_mode_var.get(),
            'devices': devices
        }
        with open(CONFIG_FILE, 'w') as f:
            json.dump(settings, f, indent=4)
    except Exception as e:
        print(f"Error saving settings: {e}")

def load_settings():
    """Loads settings and devices from a JSON file."""
    global devices
    try:
        with open(CONFIG_FILE, 'r') as f:
            settings = json.load(f)
        devices = settings.get('devices', devices)
        url_var.set(settings.get('last_url', ''))
        phone_var.set(settings.get('last_device', 'Resizable'))
        dark_mode_var.set(settings.get('dark_mode', False))
    except (FileNotFoundError, json.JSONDecodeError):
        pass # File doesn't exist or is corrupt, use defaults

# Global variables that need to be shared between threads
# We define them here so they have a global scope accessible by get_input
root = None
url_var = None
phone_var = None
current_window_is_resizable = None
dark_mode_var = None
debug_mode_var = None
keep_panel_open_var = None
is_rotated_var = None
phone_choice = None # To update combobox values

screenshot_button = None # To disable it from another thread
# --- Device presets (module-level) --------------------------------
# This must be in the global scope to be accessible by get_input() on the main thread
default_devices = {
    "Resizable": None,
    "iPhone SE (375x667)": (375, 667),
    "iPhone 15 Pro (393x852)": (393, 852),
    "iPhone 14 Pro Max (430x932)": (430, 932),
    "iPad Air (820x1180)": (820, 1180),
    "iPad Pro 12.9\" (1024x1366)": (1024, 1366),
    "Google Pixel 7 (412x915)": (412, 915),
    "Samsung Galaxy S23 (393x851)": (393, 851),
    "Samsung Galaxy S20 Ultra (412x915)": (412, 915),
    "Surface Pro 7 (912x1368)": (912, 1368),
}
# Start with default devices; will be updated by load_settings()
devices = default_devices.copy()

# --- Main Application Start ---
start_event = threading.Event()
start_event.info = {} # A dictionary to pass window info from UI thread to main thread

# A lock to ensure only one webview start process happens at a time
webview_start_lock = threading.Lock()

def start_webview_and_setup(window, device_label, debug):
    """
    This function is called by webview.start() to ensure the window
    is fully initialized before we attach events.
    """
    # Now that the webview is running, it's safe to set up events.
    setup_window_events(window, device_label)
    # You can add other post-start logic here if needed.

def launch_only_mode():
    """A special mode that just launches a webview window and exits.
    This is called when the script is re-launched by the main app."""
    url = sys.argv[2]
    device_name = sys.argv[3]
    debug = '--debug' in sys.argv

    min_size = devices.get(device_name)
    resizable = min_size is None
    width, height = min_size if min_size else (800, 600)

    window = webview.create_window(
        f"SyntaxScreen - {device_name}", url, width=width, height=height, resizable=resizable
    )
    # Use the func argument to guarantee event setup happens after initialization
    webview.start(start_webview_and_setup, (window, device_name, debug), debug=debug)

# Check if we are in "launch-only" mode
if len(sys.argv) > 1 and sys.argv[1] == '--launch-only':
    launch_only_mode()
    sys.exit()

# The main thread will wait here until the "Launch Test" button is clicked for the first time.
def run_webview_loop():
    start_event.wait()

    # Ensure this block only runs once
    with webview_start_lock:
        # Retrieve the window and its info from the event object
        window = start_event.info.get('window')
        device_label = start_event.info.get('device_label')
        # Once signaled, start the pywebview event loop on the main thread.
        webview.start(start_webview_and_setup, (window, device_label, debug_mode_var.get()), debug=debug_mode_var.get(), private_mode=False)

# Run the Tkinter UI in a separate thread so it doesn't block the main thread.
ui_thread = threading.Thread(target=create_ui)
ui_thread.daemon = True
ui_thread.start()

run_webview_loop()