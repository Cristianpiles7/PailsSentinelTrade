import { useCallback, useEffect, useState } from 'react'

// Marcador de los agentes LLM (PST_LLM/marcador.py): R por agente, setup, hora o símbolo, comparado con
// la "entrada tonta" (mismo instante, a favor del movimiento del día, mismo stop, objetivo y coste).
// Ventaja = R real − R de la entrada tonta en las mismas operaciones. Si es negativa, el agente no aporta.

const TARJETA = 'bg-[#050505] border border-zinc-800/40 rounded-2xl p-4'
const POR = [['agente', 'Agente'], ['setup', 'Setup'], ['hora', 'Hora'], ['simbolo', 'Símbolo']]
const DIAS = [7, 30, 90]

const num = (v, dec = 2) => (v === null || v === undefined ? '–' : `${v > 0 ? '+' : ''}${Number(v).toFixed(dec)}`)
const color = (v) => (v === null || v === undefined ? 'text-zinc-500' : v > 0 ? 'text-emerald-300' : v < 0 ? 'text-rose-300' : 'text-zinc-300')

export function MarcadorPanel({ api, API_BASE }) {
  const [por, setPor] = useState('agente')
  const [dias, setDias] = useState(30)
  const [datos, setDatos] = useState(null)
  const [error, setError] = useState('')

  const cargar = useCallback(async () => {
    try {
      const r = await api.get(`${API_BASE}/llm/marcador`, { params: { por, dias } })
      setDatos(r.data)
      setError(r.data.error || '')
    } catch (e) {
      setError(e?.response?.data?.detail || 'No se pudo leer el marcador')
    }
  }, [api, API_BASE, por, dias])

  useEffect(() => { cargar() }, [cargar])

  const filas = datos ? [...datos.filas].reverse() : []
  const boton = (activo) => `text-[10px] font-bold uppercase tracking-widest px-2.5 py-1 rounded-lg border ${activo
    ? 'border-indigo-500/60 text-indigo-300 bg-indigo-500/10' : 'border-zinc-800 text-zinc-500 hover:text-zinc-300'}`

  return (
    <div className={`${TARJETA} flex flex-col gap-3`}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="text-[11px] font-bold text-zinc-500 uppercase tracking-widest">Marcador frente a la entrada tonta</p>
          <p className="text-[11px] text-zinc-600">
            Ventaja = R real − R de entrar a favor del día en el mismo instante. Negativa: el agente no aporta.
          </p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {POR.map(([id, nombre]) => (
            <button key={id} className={boton(por === id)} onClick={() => setPor(id)}>{nombre}</button>
          ))}
          <span className="w-2" />
          {DIAS.map(d => (
            <button key={d} className={boton(dias === d)} onClick={() => setDias(d)}>{d} d</button>
          ))}
        </div>
      </div>
      {error && <p className="text-[11px] text-rose-300">{error}</p>}
      {datos && !error && (
        <>
          <div className="overflow-x-auto">
            <table className="w-full text-[11px]">
              <thead>
                <tr className="text-zinc-500 uppercase tracking-widest text-[10px]">
                  <th className="text-left py-1 pr-3">{POR.find(p => p[0] === por)[1]}</th>
                  <th className="text-right px-2">Ops</th>
                  <th className="text-right px-2">R total</th>
                  <th className="text-right px-2">R medio</th>
                  <th className="text-right px-2">Aciertos</th>
                  <th className="text-right px-2">R tonta</th>
                  <th className="text-right pl-2">Ventaja</th>
                </tr>
              </thead>
              <tbody>
                {filas.map(f => (
                  <tr key={String(f.clave)} className="border-t border-zinc-800/60">
                    <td className="py-1 pr-3 text-zinc-300 font-bold">{por === 'hora' && f.clave !== '?' ? `${String(f.clave).padStart(2, '0')} h` : f.clave}</td>
                    <td className="text-right px-2 text-zinc-400">{f.n}</td>
                    <td className={`text-right px-2 ${color(f.r_total)}`}>{num(f.r_total)}</td>
                    <td className={`text-right px-2 ${color(f.r_medio)}`}>{num(f.r_medio, 3)}</td>
                    <td className="text-right px-2 text-zinc-400">{f.aciertos_pct}%</td>
                    <td className={`text-right px-2 ${color(f.r_medio_tonta)}`}>{num(f.r_medio_tonta, 3)}</td>
                    <td className={`text-right pl-2 font-bold ${color(f.ventaja_r)}`}>{num(f.ventaja_r, 3)}</td>
                  </tr>
                ))}
                {datos.total && (
                  <tr className="border-t border-zinc-700 font-bold">
                    <td className="py-1 pr-3 text-white">Total</td>
                    <td className="text-right px-2 text-zinc-300">{datos.total.n}</td>
                    <td className={`text-right px-2 ${color(datos.total.r_total)}`}>{num(datos.total.r_total)}</td>
                    <td className={`text-right px-2 ${color(datos.total.r_medio)}`}>{num(datos.total.r_medio, 3)}</td>
                    <td className="text-right px-2 text-zinc-300">{datos.total.aciertos_pct}%</td>
                    <td className={`text-right px-2 ${color(datos.total.r_medio_tonta)}`}>{num(datos.total.r_medio_tonta, 3)}</td>
                    <td className={`text-right pl-2 ${color(datos.total.ventaja_r)}`}>{num(datos.total.ventaja_r, 3)}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
          <p className="text-[10px] text-zinc-600 uppercase tracking-wider font-bold">
            Desde {datos.desde} · {datos.operaciones} operaciones cerradas · {datos.con_tonta} con entrada tonta calculada
            (la calcula el revisor cada 5 min)
          </p>
        </>
      )}
    </div>
  )
}
