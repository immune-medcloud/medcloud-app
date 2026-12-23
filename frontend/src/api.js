// Siempre rutas relativas: el navegador llama a /api en el mismo origen
// y nginx (o el Ingress / ALB) lo reenvía al backend. Así la imagen del
// frontend no lleva URLs de ninguna nube compiladas dentro.
async function request(path, options = {}) {
  const res = await fetch(`/api${path}`, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) {
    const detail = Array.isArray(body.detail)
      ? body.detail.map((d) => d.msg).join(", ")
      : body.detail;
    throw new Error(detail || `Error ${res.status}`);
  }
  return body;
}

export const api = {
  info: () => request("/info"),
  doctors: () => request("/doctors"),
  patients: () => request("/patients"),
  appointments: () => request("/appointments"),
  availability: (doctorId, day) =>
    request(`/doctors/${doctorId}/availability?day=${day}`),
  createPatient: (data) =>
    request("/patients", { method: "POST", body: JSON.stringify(data) }),
  createAppointment: (data) =>
    request("/appointments", { method: "POST", body: JSON.stringify(data) }),
  cancelAppointment: (id) =>
    request(`/appointments/${id}/cancel`, { method: "PATCH" }),
};
