import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const emptyPatient = { full_name: "", document_id: "", email: "", phone: "" };
const emptyAppt = { patient_id: "", doctor_id: "", day: "", scheduled_at: "", reason: "" };

const todayISO = () => {
  const d = new Date();
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
};

export default function App() {
  const [info, setInfo] = useState(null);
  const [doctors, setDoctors] = useState([]);
  const [patients, setPatients] = useState([]);
  const [appointments, setAppointments] = useState([]);
  const [patientForm, setPatientForm] = useState(emptyPatient);
  const [apptForm, setApptForm] = useState(emptyAppt);
  const [message, setMessage] = useState(null);
  const [slots, setSlots] = useState(null); // null = aún no se eligió médico+fecha

  const load = useCallback(async () => {
    try {
      const [i, d, p, a] = await Promise.all([
        api.info(),
        api.doctors(),
        api.patients(),
        api.appointments(),
      ]);
      setInfo(i);
      setDoctors(d);
      setPatients(p);
      setAppointments(a);
    } catch (e) {
      setMessage({ type: "error", text: `No se pudo contactar la API: ${e.message}` });
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // Cargar turnos cuando hay médico y fecha
  useEffect(() => {
    const { doctor_id, day } = apptForm;
    if (!doctor_id || !day) {
      setSlots(null);
      return;
    }
    api
      .availability(doctor_id, day)
      .then((r) => setSlots(r.work_day ? r.slots : []))
      .catch((e) => notify("error", e.message));
  }, [apptForm.doctor_id, apptForm.day, appointments]);

  const notify = (type, text) => {
    setMessage({ type, text });
    setTimeout(() => setMessage(null), 4000);
  };

  async function submitPatient(e) {
    e.preventDefault();
    try {
      const payload = { ...patientForm, phone: patientForm.phone || null };
      await api.createPatient(payload);
      setPatientForm(emptyPatient);
      notify("ok", "Paciente registrado");
      load();
    } catch (err) {
      notify("error", err.message);
    }
  }

  async function submitAppointment(e) {
    e.preventDefault();
    try {
      await api.createAppointment({
        patient_id: Number(apptForm.patient_id),
        doctor_id: Number(apptForm.doctor_id),
        scheduled_at: apptForm.scheduled_at, // ya es un inicio de turno válido
        reason: apptForm.reason || null,
      });
      setApptForm(emptyAppt);
      notify("ok", "Cita agendada");
      load();
    } catch (err) {
      notify("error", err.message);
    }
  }

  async function cancel(id) {
    try {
      await api.cancelAppointment(id);
      load();
    } catch (err) {
      notify("error", err.message);
    }
  }

  const schedule = info?.schedule;

  return (
    <div className="page">
      <header>
        <h1>MedCloud</h1>
        {info && (
          <span className={`badge badge-${info.cloud}`} title="Nube que atiende la petición">
            {info.cloud} · {info.region} · v{info.version}
          </span>
        )}
      </header>

      {message && <div className={`msg msg-${message.type}`}>{message.text}</div>}

      <div className="grid">
        <section className="card">
          <h2>Nuevo paciente</h2>
          <form onSubmit={submitPatient}>
            <input required placeholder="Nombre completo" value={patientForm.full_name}
              onChange={(e) => setPatientForm({ ...patientForm, full_name: e.target.value })} />
            <input required placeholder="Documento" value={patientForm.document_id}
              onChange={(e) => setPatientForm({ ...patientForm, document_id: e.target.value })} />
            <input required type="email" placeholder="Correo" value={patientForm.email}
              onChange={(e) => setPatientForm({ ...patientForm, email: e.target.value })} />
            <input placeholder="Teléfono (opcional)" value={patientForm.phone}
              onChange={(e) => setPatientForm({ ...patientForm, phone: e.target.value })} />
            <button type="submit">Registrar</button>
          </form>
        </section>

        <section className="card">
          <h2>Agendar cita</h2>
          <form onSubmit={submitAppointment}>
            <select required value={apptForm.patient_id}
              onChange={(e) => setApptForm({ ...apptForm, patient_id: e.target.value })}>
              <option value="">Paciente…</option>
              {patients.map((p) => (
                <option key={p.id} value={p.id}>{p.full_name} ({p.document_id})</option>
              ))}
            </select>
            <select required value={apptForm.doctor_id}
              onChange={(e) => setApptForm({ ...apptForm, doctor_id: e.target.value })}>
              <option value="">Médico…</option>
              {doctors.map((d) => (
                <option key={d.id} value={d.id}>{d.full_name} — {d.specialty}</option>
              ))}
            </select>
            <input required type="date" min={todayISO()} value={apptForm.day}
              onChange={(e) => setApptForm({ ...apptForm, day: e.target.value, scheduled_at: "" })} />
            {slots !== null && slots.length === 0 && (
              <p className="hint warn">Solo se agenda de lunes a viernes. Elige otro día.</p>
            )}
            {slots !== null && slots.length > 0 && (
              <div className="slots">
                {slots.map((s) => (
                  <button type="button" key={s.start} disabled={!s.available}
                    className={`slot ${apptForm.scheduled_at === s.start ? "selected" : ""}`}
                    onClick={() => setApptForm({ ...apptForm, scheduled_at: s.start })}>
                    {s.time}
                  </button>
                ))}
              </div>
            )}
            {schedule && (
              <p className="hint">
                Turnos de {schedule.slot_minutes} min · {schedule.first_slot} a {schedule.closes_at} ·
                lunes a viernes
              </p>
            )}
            <input placeholder="Motivo (opcional)" value={apptForm.reason}
              onChange={(e) => setApptForm({ ...apptForm, reason: e.target.value })} />
            <button type="submit" disabled={!apptForm.scheduled_at}>Agendar</button>
          </form>
        </section>
      </div>

      <section className="card">
        <h2>Citas</h2>
        {appointments.length === 0 ? (
          <p className="muted">Aún no hay citas.</p>
        ) : (
          <table>
            <thead>
              <tr><th>Fecha</th><th>Paciente</th><th>Médico</th><th>Motivo</th><th>Estado</th><th></th></tr>
            </thead>
            <tbody>
              {appointments.map((a) => (
                <tr key={a.id} className={a.status === "cancelled" ? "cancelled" : ""}>
                  <td>{new Date(a.scheduled_at).toLocaleString("es", { dateStyle: "medium", timeStyle: "short" })}</td>
                  <td>{a.patient.full_name}</td>
                  <td>{a.doctor.full_name}</td>
                  <td>{a.reason || "—"}</td>
                  <td>{a.status === "scheduled" ? "Agendada" : "Cancelada"}</td>
                  <td>
                    {a.status === "scheduled" && (
                      <button className="link" onClick={() => cancel(a.id)}>Cancelar</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
