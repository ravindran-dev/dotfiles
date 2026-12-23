#include <gtk/gtk.h>
#include <gmodule.h>
#include <gdk/gdkwayland.h>
#include <glib/gstdio.h>
#include <json-c/json.h>
#include <signal.h>
#include <string.h>
#include <unistd.h>
#include <wayland-client.h>

static GFileMonitor *popup_monitor;
static GFileMonitor *theme_monitor;
static gboolean appearance_pending;

static gboolean popup_is_open(void)
{
    g_autoptr(GDir) runtime = g_dir_open(g_get_user_runtime_dir(), 0, NULL);
    if (!runtime)
        return FALSE;

    const char *name;
    while ((name = g_dir_read_name(runtime))) {
        if (!g_str_has_suffix(name, "-popup.pid"))
            continue;
        g_autofree char *path = g_build_filename(g_get_user_runtime_dir(), name, NULL);
        g_autofree char *contents = NULL;
        if (!g_file_test(path, G_FILE_TEST_IS_REGULAR) ||
            !g_file_get_contents(path, &contents, NULL, NULL))
            continue;
        char *end = NULL;
        gint64 pid = g_ascii_strtoll(contents, &end, 10);
        if (pid > 1 && pid <= G_MAXINT && end != contents && !*g_strstrip(end) &&
            kill((pid_t)pid, 0) == 0)
            return TRUE;
    }
    return FALSE;
}

static gboolean sync_bar_appearance(gpointer unused)
{
    appearance_pending = FALSE;
    gboolean open = popup_is_open();
    g_autofree char *path = g_build_filename(g_get_user_config_dir(), "dmon", "theme", "tokens.json", NULL);
    struct json_object *theme = json_object_from_file(path);
    struct json_object *id = NULL;
    const char *name = theme && json_object_object_get_ex(theme, "id", &id)
        ? json_object_get_string(id) : NULL;
    const char *palettes[] = { "mono", "frost", "amoled" };
    GList *windows = gtk_window_list_toplevels();
    for (GList *entry = windows; entry; entry = entry->next) {
        GtkWidget *widget = GTK_WIDGET(entry->data);
        if (g_strcmp0(gtk_widget_get_name(widget), "waybar") != 0)
            continue;
        GtkStyleContext *style = gtk_widget_get_style_context(widget);
        if (open)
            gtk_style_context_add_class(style, "dmon-popup-open");
        else
            gtk_style_context_remove_class(style, "dmon-popup-open");
        for (size_t i = 0; i < G_N_ELEMENTS(palettes); ++i) {
            g_autofree char *css_class = g_strconcat("dmon-theme-", palettes[i], NULL);
            if (g_strcmp0(name, palettes[i]) == 0)
                gtk_style_context_add_class(style, css_class);
            else
                gtk_style_context_remove_class(style, css_class);
        }
    }
    g_list_free(windows);
    json_object_put(theme);
    return G_SOURCE_REMOVE;
}

static void queue_bar_appearance(void)
{
    if (!appearance_pending) {
        appearance_pending = TRUE;
        g_idle_add(sync_bar_appearance, NULL);
    }
}

static void bar_appearance_changed(GFileMonitor *monitor, GFile *file, GFile *other,
                                   GFileMonitorEvent event, gpointer unused)
{
    g_autofree char *name = file ? g_file_get_basename(file) : NULL;
    g_autofree char *destination = other ? g_file_get_basename(other) : NULL;
    if ((name && (g_str_has_suffix(name, "-popup.pid") || g_str_equal(name, "tokens.json"))) ||
        (destination && (g_str_has_suffix(destination, "-popup.pid") || g_str_equal(destination, "tokens.json"))))
        queue_bar_appearance();
}

static GFileMonitor *monitor_appearance_dir(const char *path)
{
    g_autoptr(GFile) directory = g_file_new_for_path(path);
    GFileMonitor *monitor = g_file_monitor_directory(directory, G_FILE_MONITOR_WATCH_MOVES, NULL, NULL);
    if (monitor)
        g_signal_connect(monitor, "changed", G_CALLBACK(bar_appearance_changed), NULL);
    return monitor;
}

static void watch_bar_appearance(void)
{
    if (!popup_monitor)
        popup_monitor = monitor_appearance_dir(g_get_user_runtime_dir());
    if (!theme_monitor) {
        g_autofree char *path = g_build_filename(g_get_user_config_dir(), "dmon", "theme", NULL);
        theme_monitor = monitor_appearance_dir(path);
    }
    queue_bar_appearance();
}

static gboolean publish_workspaces(gpointer data)
{
    GtkWidget *box = GTK_WIDGET(data);
    g_object_set_data(G_OBJECT(box), "dmon-publish-workspaces", NULL);
    if (!gtk_widget_get_mapped(box))
        return G_SOURCE_REMOVE;

    GtkWidget *bar = gtk_widget_get_toplevel(box);
    GdkWindow *window = gtk_widget_get_window(bar);
    if (!window || !GDK_IS_WAYLAND_WINDOW(window))
        return G_SOURCE_REMOVE;
    struct wl_surface *surface = gdk_wayland_window_get_wl_surface(window);
    if (!surface)
        return G_SOURCE_REMOVE;

    const gchar *prefix = "sway-workspace-";
    struct json_object *targets = json_object_new_array();
    GList *children = gtk_container_get_children(GTK_CONTAINER(box));
    for (GList *entry = children; entry; entry = entry->next) {
        GtkWidget *button = GTK_WIDGET(entry->data);
        const gchar *name = gtk_widget_get_name(button);
        gint x, y;
        if (!GTK_IS_BUTTON(button) || !g_str_has_prefix(name, prefix) ||
            !gtk_widget_get_mapped(button) ||
            !gtk_widget_translate_coordinates(button, bar, 0, 0, &x, &y))
            continue;
        struct json_object *target = json_object_new_object();
        json_object_object_add(target, "workspace", json_object_new_string(name + strlen(prefix)));
        json_object_object_add(target, "x", json_object_new_int(x));
        json_object_object_add(target, "y", json_object_new_int(y));
        json_object_object_add(target, "width", json_object_new_int(gtk_widget_get_allocated_width(button)));
        json_object_object_add(target, "height", json_object_new_int(gtk_widget_get_allocated_height(button)));
        json_object_array_add(targets, target);
    }
    g_list_free(children);
    g_autofree gchar *name = g_strdup_printf("dmon-workspaces-%ld-%u.json",
        (long)getpid(), wl_proxy_get_id((struct wl_proxy *)surface));
    g_autofree gchar *path = g_build_filename(g_get_user_runtime_dir(), name, NULL);
    if (g_file_set_contents(path, json_object_to_json_string_ext(targets, JSON_C_TO_STRING_PLAIN), -1, NULL))
        g_object_set_data_full(G_OBJECT(box), "dmon-workspace-map", g_strdup(path), g_free);
    json_object_put(targets);
    return G_SOURCE_REMOVE;
}

static void workspace_box_allocated(GtkWidget *box, GtkAllocation *allocation, gpointer data)
{
    if (!g_object_get_data(G_OBJECT(box), "dmon-publish-workspaces")) {
        g_object_set_data(G_OBJECT(box), "dmon-publish-workspaces", GINT_TO_POINTER(1));
        g_idle_add_full(G_PRIORITY_DEFAULT_IDLE, publish_workspaces, g_object_ref(box), g_object_unref);
    }
}

static void workspace_box_unmapped(GtkWidget *box, gpointer data)
{
    const gchar *path = g_object_get_data(G_OBJECT(box), "dmon-workspace-map");
    if (path)
        g_unlink(path);
}

static void workspace_button_unmapped(GtkWidget *button, gpointer data)
{
    GtkWidget *box = gtk_widget_get_parent(button);
    if (box && g_strcmp0(gtk_widget_get_name(box), "workspaces") == 0)
        workspace_box_allocated(box, NULL, NULL);
}

static void open_format_wheel(GtkWidget *button, GdkDragContext *drag,
                              gint x, gint y, GtkSelectionData *data,
                              guint info, guint time, gpointer user_data)
{
    g_auto(GStrv) uris = gtk_selection_data_get_uris(data);
    g_autoptr(GPtrArray) args = g_ptr_array_new_with_free_func(g_free);
    g_ptr_array_add(args, g_build_filename(g_get_user_config_dir(), "sway", "dmon-run.sh", NULL));
    g_ptr_array_add(args, g_strdup("format-wheel"));
    for (gchar **uri = uris; uri && *uri; uri++) {
        g_autoptr(GFile) file = g_file_new_for_uri(*uri);
        gchar *path = g_file_get_path(file);
        if (path)
            g_ptr_array_add(args, path);
    }

    gboolean accepted = FALSE;
    if (args->len > 2) {
        g_autoptr(GError) error = NULL;
        g_ptr_array_add(args, NULL);
        accepted = g_spawn_async(NULL, (gchar **)args->pdata, NULL, 0,
                                 NULL, NULL, NULL, &error);
        if (!accepted)
            g_warning("Could not open Dmon Format Wheel: %s", error->message);
    }
    gtk_drag_finish(drag, accepted, FALSE, time);
}

static gboolean attach_drop_target(GSignalInvocationHint *hint,
                                   guint n_values, const GValue *values, gpointer data)
{
    GtkWidget *button = g_value_get_object(values);
    if (GTK_IS_WINDOW(button) && g_strcmp0(gtk_widget_get_name(button), "waybar") == 0)
        watch_bar_appearance();
    if (GTK_IS_BOX(button) && g_strcmp0(gtk_widget_get_name(button), "workspaces") == 0) {
        if (!g_object_get_data(G_OBJECT(button), "dmon-workspace-hook")) {
            g_object_set_data(G_OBJECT(button), "dmon-workspace-hook", GINT_TO_POINTER(1));
            g_signal_connect(button, "size-allocate", G_CALLBACK(workspace_box_allocated), NULL);
            g_signal_connect(button, "unmap", G_CALLBACK(workspace_box_unmapped), NULL);
        }
        workspace_box_allocated(button, NULL, NULL);
        return TRUE;
    }
    if (!GTK_IS_BUTTON(button) || g_object_get_data(G_OBJECT(button), "dmon-file-drop"))
        return TRUE;
    GtkWidget *box = gtk_widget_get_parent(button);
    if (box && g_strcmp0(gtk_widget_get_name(box), "workspaces") == 0) {
        if (!g_object_get_data(G_OBJECT(button), "dmon-workspace-hook")) {
            g_object_set_data(G_OBJECT(button), "dmon-workspace-hook", GINT_TO_POINTER(1));
            g_signal_connect(button, "unmap", G_CALLBACK(workspace_button_unmapped), NULL);
        }
        workspace_box_allocated(box, NULL, NULL);
        return TRUE;
    }
    for (GtkWidget *parent = gtk_widget_get_parent(button); parent;
         parent = gtk_widget_get_parent(parent)) {
        GtkStyleContext *style = gtk_widget_get_style_context(parent);
        if (g_strcmp0(gtk_widget_get_name(parent), "image") != 0 ||
            !gtk_style_context_has_class(style, "dmon"))
            continue;
        const GtkTargetEntry target = { (gchar *)"text/uri-list", 0, 0 };
        gtk_drag_dest_set(button, GTK_DEST_DEFAULT_ALL, &target, 1, GDK_ACTION_COPY);
        g_signal_connect(button, "drag-data-received", G_CALLBACK(open_format_wheel), NULL);
        g_object_set_data(G_OBJECT(button), "dmon-file-drop", GINT_TO_POINTER(1));
        break;
    }
    return TRUE;
}

G_MODULE_EXPORT void gtk_module_init(gint *argc, gchar ***argv)
{
    gpointer widget_class = g_type_class_ref(GTK_TYPE_WIDGET);
    guint map = g_signal_lookup("map", GTK_TYPE_WIDGET);
    g_signal_add_emission_hook(map, 0, attach_drop_target, NULL, NULL);
    g_type_class_unref(widget_class);
}
