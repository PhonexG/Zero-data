#include "my_application.h"

#include <arpa/inet.h>
#include <fcntl.h>
#include <netinet/in.h>
#include <signal.h>
#include <sys/socket.h>
#include <sys/wait.h>
#include <unistd.h>

#include <flutter_linux/flutter_linux.h>
#ifdef GDK_WINDOWING_X11
#include <gdk/gdkx.h>
#endif

#include "flutter/generated_plugin_registrant.h"

struct _MyApplication {
  GtkApplication parent_instance;
  char** dart_entrypoint_arguments;
  GPid backend_pid;
  gboolean backend_started;
  char* backend_url;
  char* backend_token;
  GtkWindow* window;
};

G_DEFINE_TYPE(MyApplication, my_application, GTK_TYPE_APPLICATION)

static int find_free_loopback_port() {
  int fd = socket(AF_INET, SOCK_STREAM, 0);
  if (fd < 0) return 0;
  struct sockaddr_in addr;
  addr.sin_family = AF_INET;
  addr.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
  addr.sin_port = 0;
  int port = 0;
  if (bind(fd, reinterpret_cast<struct sockaddr*>(&addr), sizeof(addr)) == 0) {
    socklen_t len = sizeof(addr);
    if (getsockname(fd, reinterpret_cast<struct sockaddr*>(&addr), &len) == 0) {
      port = ntohs(addr.sin_port);
    }
  }
  close(fd);
  return port;
}

static char* generate_ephemeral_token() {
  unsigned char buf[24];
  int fd = open("/dev/urandom", O_RDONLY);
  if (fd < 0) return nullptr;
  ssize_t n = read(fd, buf, sizeof(buf));
  close(fd);
  if (n != static_cast<ssize_t>(sizeof(buf))) return nullptr;
  static const char hex[] = "0123456789abcdef";
  char* out = static_cast<char*>(g_malloc(sizeof(buf) * 2 + 1));
  for (size_t i = 0; i < sizeof(buf); i++) {
    out[i * 2] = hex[(buf[i] >> 4) & 0xF];
    out[i * 2 + 1] = hex[buf[i] & 0xF];
  }
  out[sizeof(buf) * 2] = '\0';
  return out;
}

static char* resolve_exe_dir() {
  g_autofree char* exe_path = g_file_read_link("/proc/self/exe", nullptr);
  if (exe_path == nullptr) return nullptr;
  return g_path_get_dirname(exe_path);
}

static char* resolve_python_bin(const char* exe_dir) {
  const char* env_py = g_getenv("ZDG_PYTHON");
  if (env_py != nullptr && env_py[0] != '\0') return g_strdup(env_py);
  if (exe_dir != nullptr) {
    g_autofree char* bundled = g_build_filename(exe_dir, "python", "bin", "python3", nullptr);
    if (g_file_test(bundled, G_FILE_TEST_IS_EXECUTABLE)) return g_steal_pointer(&bundled);
  }
  return g_strdup("python3");
}

static char* resolve_pythonpath(const char* exe_dir) {
  const char* env_pp = g_getenv("ZDG_PYTHONPATH");
  if (env_pp != nullptr && env_pp[0] != '\0') return g_strdup(env_pp);
  if (exe_dir != nullptr) {
    g_autofree char* bundled = g_build_filename(exe_dir, "backend", nullptr);
    g_autofree char* marker = g_build_filename(bundled, "zero_data", "__init__.py", nullptr);
    if (g_file_test(marker, G_FILE_TEST_EXISTS)) return g_steal_pointer(&bundled);
    // Walk up from exe_dir (useful for local development builds)
    char* cur = g_strdup(exe_dir);
    for (int depth = 0; depth < 8 && cur != nullptr; depth++) {
      g_autofree char* candidate = g_build_filename(cur, "src", "zero_data", "__init__.py", nullptr);
      if (g_file_test(candidate, G_FILE_TEST_EXISTS)) {
        char* src_dir = g_build_filename(cur, "src", nullptr);
        g_free(cur);
        return src_dir;
      }
      char* parent = g_path_get_dirname(cur);
      if (g_strcmp0(parent, cur) == 0) {
        g_free(parent);
        break;
      }
      g_free(cur);
      cur = parent;
    }
    g_free(cur);
  }
  g_autofree char* cwd = g_get_current_dir();
  g_autofree char* cwd_marker = g_build_filename(cwd, "src", "zero_data", "__init__.py", nullptr);
  if (g_file_test(cwd_marker, G_FILE_TEST_EXISTS)) {
    return g_build_filename(cwd, "src", nullptr);
  }
  return nullptr;
}

static void append_dart_arg(MyApplication* self, const char* arg) {
  guint len = self->dart_entrypoint_arguments != nullptr
                  ? g_strv_length(self->dart_entrypoint_arguments)
                  : 0;
  char** updated = g_new(char*, len + 2);
  for (guint i = 0; i < len; i++) {
    updated[i] = self->dart_entrypoint_arguments[i];
  }
  updated[len] = g_strdup(arg);
  updated[len + 1] = nullptr;
  g_free(self->dart_entrypoint_arguments);
  self->dart_entrypoint_arguments = updated;
}

static void start_backend_sidecar(MyApplication* self) {
  const char* no_sidecar = g_getenv("ZDG_NO_SIDECAR");
  if (g_strcmp0(no_sidecar, "1") == 0) return;
  const char* ext_url = g_getenv("API_BASE_URL");
  if (ext_url != nullptr && ext_url[0] != '\0') return;
  if (self->dart_entrypoint_arguments != nullptr) {
    for (int i = 0; self->dart_entrypoint_arguments[i] != nullptr; i++) {
      if (g_str_has_prefix(self->dart_entrypoint_arguments[i], "--api-url=")) {
        return;
      }
    }
  }
  int port = find_free_loopback_port();
  if (port <= 0) return;
  g_autofree char* token = generate_ephemeral_token();
  if (token == nullptr) return;
  g_autofree char* exe_dir = resolve_exe_dir();
  g_autofree char* py_bin = resolve_python_bin(exe_dir);
  g_autofree char* py_path = resolve_pythonpath(exe_dir);
  g_autofree char* port_str = g_strdup_printf("%d", port);
  g_autofree char* data_dir =
      g_build_filename(g_get_user_data_dir(), "zero-data", nullptr);
  g_mkdir_with_parents(data_dir, 0700);

  char** envp = g_get_environ();
  envp = g_environ_setenv(envp, "ZDG_HOST", "127.0.0.1", TRUE);
  envp = g_environ_setenv(envp, "ZDG_PORT", port_str, TRUE);
  envp = g_environ_setenv(envp, "ZDG_API_TOKEN", token, TRUE);
  envp = g_environ_setenv(envp, "ZDG_DATA_DIR", data_dir, TRUE);
  envp = g_environ_setenv(envp, "POLARS_MAX_THREADS", "1", TRUE);
  envp = g_environ_setenv(envp, "OPENBLAS_NUM_THREADS", "1", TRUE);
  envp = g_environ_setenv(envp, "PYTHONDONTWRITEBYTECODE", "1", TRUE);
  if (py_path != nullptr) {
    envp = g_environ_setenv(envp, "PYTHONPATH", py_path, TRUE);
  }

  gchar* argv[] = {py_bin, const_cast<gchar*>("-m"),
                   const_cast<gchar*>("zero_data.server"), nullptr};
  g_autoptr(GError) error = nullptr;
  if (!g_spawn_async(
          nullptr, argv, envp,
          static_cast<GSpawnFlags>(G_SPAWN_SEARCH_PATH |
                                   G_SPAWN_DO_NOT_REAP_CHILD),
          nullptr, nullptr, &self->backend_pid, &error)) {
    g_warning("Failed to start local Zero-Data backend sidecar: %s",
              error->message);
    g_strfreev(envp);
    return;
  }
  g_strfreev(envp);
  self->backend_started = TRUE;
  self->backend_url = g_strdup_printf("http://127.0.0.1:%d", port);
  self->backend_token = g_strdup(token);

  g_autofree char* url_arg = g_strdup_printf("--api-url=%s", self->backend_url);
  g_autofree char* tok_arg = g_strdup_printf("--api-token=%s", self->backend_token);
  append_dart_arg(self, url_arg);
  append_dart_arg(self, tok_arg);
}

static void stop_backend_sidecar(MyApplication* self) {
  if (!self->backend_started || self->backend_pid <= 0) return;
  kill(self->backend_pid, SIGTERM);
  int status = 0;
  gboolean exited = FALSE;
  for (int i = 0; i < 30; i++) {
    pid_t res = waitpid(self->backend_pid, &status, WNOHANG);
    if (res == self->backend_pid || res < 0) {
      exited = TRUE;
      break;
    }
    g_usleep(50000);
  }
  if (!exited) {
    kill(self->backend_pid, SIGKILL);
    waitpid(self->backend_pid, &status, 0);
  }
  g_spawn_close_pid(self->backend_pid);
  self->backend_pid = 0;
  self->backend_started = FALSE;
}

static char* window_state_path() {
  return g_build_filename(g_get_user_config_dir(), "zero-data", "window.ini",
                          nullptr);
}

static void restore_window_geometry(GtkWindow* window) {
  g_autofree char* path = window_state_path();
  g_autoptr(GKeyFile) kf = g_key_file_new();
  if (!g_key_file_load_from_file(kf, path, G_KEY_FILE_NONE, nullptr)) {
    gtk_window_set_default_size(window, 1280, 720);
    return;
  }
  gint w = g_key_file_get_integer(kf, "window", "width", nullptr);
  gint h = g_key_file_get_integer(kf, "window", "height", nullptr);
  gboolean max = g_key_file_get_boolean(kf, "window", "maximized", nullptr);
  gtk_window_set_default_size(window, w >= 900 ? w : 1280, h >= 600 ? h : 720);
  if (max) gtk_window_maximize(window);
}

static gboolean on_window_delete_event(GtkWidget* widget, GdkEvent* event,
                                       gpointer user_data) {
  GtkWindow* window = GTK_WINDOW(widget);
  gint w = 1280, h = 720;
  gtk_window_get_size(window, &w, &h);
  gboolean max = gtk_window_is_maximized(window);
  g_autoptr(GKeyFile) kf = g_key_file_new();
  g_key_file_set_integer(kf, "window", "width", w);
  g_key_file_set_integer(kf, "window", "height", h);
  g_key_file_set_boolean(kf, "window", "maximized", max);
  g_autofree char* path = window_state_path();
  g_autofree char* dir = g_path_get_dirname(path);
  g_mkdir_with_parents(dir, 0700);
  g_key_file_save_to_file(kf, path, nullptr);
  return FALSE;
}

// Called when first Flutter frame received.
static void first_frame_cb(MyApplication* self, FlView* view) {
  gtk_widget_show(gtk_widget_get_toplevel(GTK_WIDGET(view)));
}

// Implements GApplication::activate.
static void my_application_activate(GApplication* application) {
  MyApplication* self = MY_APPLICATION(application);
  start_backend_sidecar(self);

  GtkWindow* window =
      GTK_WINDOW(gtk_application_window_new(GTK_APPLICATION(application)));
  self->window = window;

  gboolean use_header_bar = TRUE;
#ifdef GDK_WINDOWING_X11
  GdkScreen* screen = gtk_window_get_screen(window);
  if (GDK_IS_X11_SCREEN(screen)) {
    const gchar* wm_name = gdk_x11_screen_get_window_manager_name(screen);
    if (g_strcmp0(wm_name, "GNOME Shell") != 0) {
      use_header_bar = FALSE;
    }
  }
#endif
  if (use_header_bar) {
    GtkHeaderBar* header_bar = GTK_HEADER_BAR(gtk_header_bar_new());
    gtk_widget_show(GTK_WIDGET(header_bar));
    gtk_header_bar_set_title(header_bar, "Zero-Data");
    gtk_header_bar_set_show_close_button(header_bar, TRUE);
    gtk_window_set_titlebar(window, GTK_WIDGET(header_bar));
  } else {
    gtk_window_set_title(window, "Zero-Data");
  }

  GdkGeometry hints;
  hints.min_width = 900;
  hints.min_height = 600;
  gtk_window_set_geometry_hints(window, nullptr, &hints, GDK_HINT_MIN_SIZE);
  restore_window_geometry(window);
  g_signal_connect(window, "delete-event",
                   G_CALLBACK(on_window_delete_event), self);

  g_autoptr(FlDartProject) project = fl_dart_project_new();
  fl_dart_project_set_dart_entrypoint_arguments(
      project, self->dart_entrypoint_arguments);

  FlView* view = fl_view_new(project);
  GdkRGBA background_color;
  gdk_rgba_parse(&background_color, "#0d141b");
  fl_view_set_background_color(view, &background_color);
  gtk_widget_show(GTK_WIDGET(view));
  gtk_container_add(GTK_CONTAINER(window), GTK_WIDGET(view));

  g_signal_connect_swapped(view, "first-frame", G_CALLBACK(first_frame_cb),
                           self);
  gtk_widget_realize(GTK_WIDGET(view));

  fl_register_plugins(FL_PLUGIN_REGISTRY(view));

  gtk_widget_grab_focus(GTK_WIDGET(view));
}

// Implements GApplication::local_command_line.
static gboolean my_application_local_command_line(GApplication* application,
                                                  gchar*** arguments,
                                                  int* exit_status) {
  MyApplication* self = MY_APPLICATION(application);
  self->dart_entrypoint_arguments = g_strdupv(*arguments + 1);

  g_autoptr(GError) error = nullptr;
  if (!g_application_register(application, nullptr, &error)) {
    g_warning("Failed to register: %s", error->message);
    *exit_status = 1;
    return TRUE;
  }

  g_application_activate(application);
  *exit_status = 0;

  return TRUE;
}

// Implements GApplication::startup.
static void my_application_startup(GApplication* application) {
  G_APPLICATION_CLASS(my_application_parent_class)->startup(application);
}

// Implements GApplication::shutdown.
static void my_application_shutdown(GApplication* application) {
  MyApplication* self = MY_APPLICATION(application);
  stop_backend_sidecar(self);
  G_APPLICATION_CLASS(my_application_parent_class)->shutdown(application);
}

// Implements GObject::dispose.
static void my_application_dispose(GObject* object) {
  MyApplication* self = MY_APPLICATION(object);
  stop_backend_sidecar(self);
  g_clear_pointer(&self->dart_entrypoint_arguments, g_strfreev);
  g_clear_pointer(&self->backend_url, g_free);
  g_clear_pointer(&self->backend_token, g_free);
  G_OBJECT_CLASS(my_application_parent_class)->dispose(object);
}

static void my_application_class_init(MyApplicationClass* klass) {
  G_APPLICATION_CLASS(klass)->activate = my_application_activate;
  G_APPLICATION_CLASS(klass)->local_command_line =
      my_application_local_command_line;
  G_APPLICATION_CLASS(klass)->startup = my_application_startup;
  G_APPLICATION_CLASS(klass)->shutdown = my_application_shutdown;
  G_OBJECT_CLASS(klass)->dispose = my_application_dispose;
}

static void my_application_init(MyApplication* self) {
  self->backend_pid = 0;
  self->backend_started = FALSE;
  self->backend_url = nullptr;
  self->backend_token = nullptr;
  self->window = nullptr;
}

MyApplication* my_application_new() {
  g_set_prgname(APPLICATION_ID);

  return MY_APPLICATION(g_object_new(my_application_get_type(),
                                     "application-id", APPLICATION_ID, "flags",
                                     G_APPLICATION_NON_UNIQUE, nullptr));
}
