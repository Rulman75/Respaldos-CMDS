import React, { useEffect, useState, useCallback } from 'react'
import {
  LayoutDashboard,
  Monitor,
  HardDrive,
  ClipboardList,
  Shield,
  Download,
  LogOut,
  Database,
  ShieldCheck,
  User,
  Lock,
  Eye,
  EyeOff,
  AlertCircle,
  RefreshCw,
  FileSpreadsheet,
  TrendingDown,
  FileText,
} from 'lucide-react'
import * as XLSX from 'xlsx'
import { apiRequest, downloadWithAuth, getToken, setToken } from './api.js'

function formatBytes(bytes) {
  if (!bytes) return '0 B'
  const units = ['B', 'KB', 'MB', 'GB', 'TB']
  let v = Number(bytes)
  let i = 0
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024
    i++
  }
  return `${v.toFixed(2)} ${units[i]}`
}

export default function App() {
  const [user, setUser] = useState(null)
  const [tab, setTab] = useState('dashboard')
  const [summary, setSummary] = useState(null)
  const [devices, setDevices] = useState([])
  const [jobs, setJobs] = useState([])
  const [audit, setAudit] = useState([])
  const [users, setUsers] = useState([])
  const [selectedIds, setSelectedIds] = useState([])
  const [filterCat, setFilterCat] = useState('')
  const [filterProfile, setFilterProfile] = useState('')
  const [filterLastBackup, setFilterLastBackup] = useState('')
  const [filterOnline, setFilterOnline] = useState('')
  const [search, setSearch] = useState('')
  const [jobSearch, setJobSearch] = useState('')
  const [jobFilterCat, setJobFilterCat] = useState('')
  const [jobFilterProfile, setJobFilterProfile] = useState('')
  const [jobFilterStatus, setJobFilterStatus] = useState('')
  const [jobFilterOnline, setJobFilterOnline] = useState('')
  const [devSort, setDevSort] = useState({ key: 'estimated_files_gb', dir: 'desc' })
  const [jobSort, setJobSort] = useState({ key: 'id', dir: 'desc' })
  const [lossReport, setLossReport] = useState(null)
  const [lossMinDrop, setLossMinDrop] = useState(1)
  const [lossSearch, setLossSearch] = useState('')
  const [lossCat, setLossCat] = useState('')
  const [bulkCat, setBulkCat] = useState('SLEP')
  const [bulkProfile, setBulkProfile] = useState('SOLO_ARCHIVOS')
  const [message, setMessage] = useState(null)
  const [error, setError] = useState(null)

  // Login form
  const [loginUser, setLoginUser] = useState('admin')
  const [loginPass, setLoginPass] = useState('')
  const [showPass, setShowPass] = useState(false)

  // New user form
  const [newUser, setNewUser] = useState({ username: '', full_name: '', password: '', role: 'operador' })
  // Settings form
  const [cfgForm, setCfgForm] = useState({
    min_free_disk_gb: 200,
    max_concurrent_jobs: 6,
    default_bandwidth_mbps: 10,
    public_url: '',
  })

  const notify = (msg) => {
    setError(null)
    setMessage(msg)
    setTimeout(() => setMessage(null), 5000)
  }

  const loadAll = useCallback(async () => {
    if (!getToken()) return
    try {
      const [me, sum, devs, jbs] = await Promise.all([
        apiRequest('/api/auth/me'),
        apiRequest('/api/dashboard/summary'),
        apiRequest(`/api/devices?${new URLSearchParams({ ...(filterCat ? { category: filterCat } : {}), ...(search ? { search } : {}) })}`),
        apiRequest('/api/jobs'),
      ])
      setUser(me)
      setSummary(sum)
      setDevices(devs)
      setJobs(jbs)
      setCfgForm({
        min_free_disk_gb: sum.settings.min_free_disk_gb,
        max_concurrent_jobs: sum.settings.max_concurrent_jobs,
        default_bandwidth_mbps: sum.settings.default_bandwidth_mbps,
        public_url: sum.settings.public_url,
      })
      if (tab === 'audit') {
        setAudit(await apiRequest('/api/audit'))
      }
      if (tab === 'dataloss') {
        setLossReport(await apiRequest(`/api/reports/data-loss?min_drop_gb=${lossMinDrop}`))
      }
      if (tab === 'settings' && me.role === 'admin') {
        setUsers(await apiRequest('/api/users'))
      }
    } catch (e) {
      setError(e.message)
      if (!getToken()) setUser(null)
    }
  }, [filterCat, search, tab, lossMinDrop])

  useEffect(() => {
    if (getToken()) {
      loadAll()
      const timer = setInterval(loadAll, 5000)
      return () => clearInterval(timer)
    }
  }, [loadAll])

  async function handleLogin(e) {
    e.preventDefault()
    setError(null)
    try {
      const data = await apiRequest('/api/auth/login', {
        method: 'POST',
        body: JSON.stringify({ username: loginUser, password: loginPass }),
      })
      setToken(data.access_token)
      setUser(data.user)
      setLoginPass('')
      await loadAll()
    } catch (err) {
      setError(err.message)
    }
  }

  function handleLogout() {
    setToken('')
    setUser(null)
    setSummary(null)
  }

  function toggleSort(setter, current, key) {
    if (current.key === key) {
      setter({ key, dir: current.dir === 'asc' ? 'desc' : 'asc' })
    } else {
      setter({ key, dir: 'desc' })
    }
  }

  function sortIndicator(current, key) {
    if (current.key !== key) return ' ↕'
    return current.dir === 'asc' ? ' ▲' : ' ▼'
  }

  const filteredDevices = devices
    .filter((d) => {
      if (filterProfile && d.backup_profile !== filterProfile) return false
      if (filterOnline === 'ONLINE' && !d.is_online) return false
      if (filterOnline === 'OFFLINE' && d.is_online) return false
      if (filterLastBackup) {
        const st = d.latest_job ? d.latest_job.status : 'SIN_RESPALDO'
        if (st !== filterLastBackup) return false
      }
      return true
    })
    .sort((a, b) => {
      const m = devSort.dir === 'asc' ? 1 : -1
      const getVal = (d) => {
        switch (devSort.key) {
          case 'hostname': return (d.hostname || '').toLowerCase()
          case 'ip_address': return (d.ip_address || '').toLowerCase()
          case 'ad_user': return (d.ad_user || '').toLowerCase()
          case 'estimated_files_gb': return Number(d.estimated_files_gb || 0)
          case 'category': return d.category || ''
          case 'backup_profile': return d.backup_profile || ''
          case 'latest_job': return d.latest_job?.status || 'ZZZ'
          default: return Number(d.id || 0)
        }
      }
      const va = getVal(a)
      const vb = getVal(b)
      if (va < vb) return -1 * m
      if (va > vb) return 1 * m
      return 0
    })

  const filteredJobs = jobs
    .filter((j) => {
      if (jobFilterCat && j.category_snapshot !== jobFilterCat) return false
      if (jobFilterProfile && j.profile !== jobFilterProfile) return false
      if (jobFilterStatus && j.status !== jobFilterStatus) return false
      if (jobFilterOnline === 'ONLINE' && !j.agent_online) return false
      if (jobFilterOnline === 'OFFLINE' && j.agent_online) return false
      if (jobSearch) {
        const q = jobSearch.toLowerCase()
        const hay =
          (j.hostname || '').toLowerCase().includes(q) ||
          (j.ad_user || '').toLowerCase().includes(q) ||
          (j.department || '').toLowerCase().includes(q) ||
          String(j.id).includes(q)
        if (!hay) return false
      }
      return true
    })
    .sort((a, b) => {
      const m = jobSort.dir === 'asc' ? 1 : -1
      const getVal = (j) => {
        switch (jobSort.key) {
          case 'id': return Number(j.id || 0)
          case 'hostname': return (j.hostname || '').toLowerCase()
          case 'category_snapshot': return j.category_snapshot || ''
          case 'profile': return j.profile || ''
          case 'status': return j.status || ''
          case 'progress_percent': return Number(j.progress_percent || 0)
          case 'uploaded_bytes': return Number(j.uploaded_bytes || 0)
          default: return Number(j.id || 0)
        }
      }
      const va = getVal(a)
      const vb = getVal(b)
      if (va < vb) return -1 * m
      if (va > vb) return 1 * m
      return 0
    })

  function exportDevicesExcel() {
    const rows = filteredDevices.map((d) => ({
      Equipo: d.hostname,
      Estado_Linea: d.is_online ? 'En línea' : 'Desconectado',
      IP: d.ip_address || '',
      VLAN: d.subnet_vlan || '',
      Usuario_AD: d.ad_user || '',
      Departamento: d.department || '',
      Sistema_Operativo: d.os_version || '',
      Categoria: d.category,
      Perfil_Respaldo: d.backup_profile,
      Estimado_Inicial_GB: d.initial_estimated_files_gb ?? d.estimated_files_gb ?? 0,
      Estimado_Actual_GB: d.estimated_files_gb ?? 0,
      Disco_Usado_Inicial_GB: d.initial_disk_used_gb ?? d.disk_used_gb ?? 0,
      Disco_Usado_Actual_GB: d.disk_used_gb ?? 0,
      Variacion_Disco_GB: d.disk_delta_gb ?? 0,
      Ultimo_Respaldo: d.latest_job ? d.latest_job.status : 'Sin respaldos',
      Codigo_Acta: d.latest_job?.acta_code || '',
    }))
    const ws = XLSX.utils.json_to_sheet(rows)
    const wb = XLSX.utils.book_new()
    XLSX.utils.book_append_sheet(wb, ws, 'Inventario_Equipos')
    const today = new Date().toISOString().slice(0, 10)
    XLSX.writeFile(wb, `Inventario_Equipos_CMDS_${today}.xlsx`)
  }

  function exportJobsExcel() {
    const rows = filteredJobs.map((j) => ({
      ID: j.id,
      Equipo: j.hostname,
      Usuario_AD: j.ad_user || '',
      Departamento: j.department || '',
      VLAN: j.subnet_vlan || '',
      Categoria: j.category_snapshot,
      Perfil: j.profile,
      Estado: j.status,
      Progreso_Pct: j.progress_percent,
      Transferido_GB: Number(((j.uploaded_bytes || 0) / 1024 ** 3).toFixed(2)),
      Total_Estimado_GB: Number((((j.display_total_bytes || j.total_bytes || 0)) / 1024 ** 3).toFixed(2)),
      Paquetes: j.files_count || 0,
      SHA256_Manifiesto: j.manifest_sha256 || '',
      Codigo_Acta: j.acta_code || '',
      Inicio_UTC: j.started_at || '',
      Termino_UTC: j.finished_at || '',
      Error: j.error_message || '',
    }))
    const ws = XLSX.utils.json_to_sheet(rows)
    const wb = XLSX.utils.book_new()
    XLSX.utils.book_append_sheet(wb, ws, 'Cola_Respaldos')
    const today = new Date().toISOString().slice(0, 10)
    XLSX.writeFile(wb, `Cola_Respaldos_CMDS_${today}.xlsx`)
  }

  const filteredLossItems = (lossReport?.items || []).filter((r) => {
    if (lossCat && r.category !== lossCat) return false
    if (lossSearch) {
      const q = lossSearch.toLowerCase()
      return (
        (r.hostname || '').toLowerCase().includes(q) ||
        (r.ad_user || '').toLowerCase().includes(q) ||
        (r.department || '').toLowerCase().includes(q) ||
        (r.subnet_vlan || '').toLowerCase().includes(q)
      )
    }
    return true
  })

  function exportDataLossExcel() {
    const rows = filteredLossItems.map((r) => ({
      Equipo: r.hostname,
      Usuario_AD: r.ad_user || '',
      Departamento: r.department || '',
      IP: r.ip_address || '',
      VLAN: r.subnet_vlan || '',
      Categoria: r.category,
      Disco_Inicial_GB: r.initial_disk_used_gb,
      Disco_Actual_GB: r.disk_used_gb,
      Variacion_GB: r.disk_delta_gb,
      Reduccion_Porcentaje: r.drop_percent,
      Estado_Respaldo: r.latest_job_status,
      Codigo_Acta: r.acta_code || '',
      Ultima_Medicion_UTC: r.last_seen || '',
    }))
    const ws = XLSX.utils.json_to_sheet(rows)
    const wb = XLSX.utils.book_new()
    XLSX.utils.book_append_sheet(wb, ws, 'Control_Variacion')
    const today = new Date().toISOString().slice(0, 10)
    XLSX.writeFile(wb, `Control_Variacion_Informacion_CMDS_${today}.xlsx`)
  }

  function toggleSelect(id) {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))
  }

  function toggleSelectAll() {
    if (filteredDevices.length > 0 && filteredDevices.every((d) => selectedIds.includes(d.id))) {
      setSelectedIds([])
    } else {
      setSelectedIds(filteredDevices.map((d) => d.id))
    }
  }

  async function handleBulkClassify() {
    if (!selectedIds.length) return
    try {
      const res = await apiRequest('/api/devices/bulk-classify', {
        method: 'POST',
        body: JSON.stringify({
          device_ids: selectedIds,
          category: bulkCat,
          backup_profile: bulkProfile,
        }),
      })
      notify(`Actualizados ${res.updated} equipos (${bulkCat} / ${bulkProfile})`)
      setSelectedIds([])
      await loadAll()
    } catch (err) {
      setError(err.message)
    }
  }

  async function handleStartBackups(ids) {
    if (!ids.length) return
    try {
      const res = await apiRequest('/api/jobs', {
        method: 'POST',
        body: JSON.stringify({ device_ids: ids }),
      })
      const skipMsg = res.skipped?.length ? ` | Omitidos por duplicado: ${res.skipped.join(', ')}` : ''
      notify(`Se encolaron/reanudaron ${res.count} trabajos de respaldo${skipMsg}`)
      setSelectedIds([])
      setTab('jobs')
      await loadAll()
    } catch (err) {
      setError(err.message)
    }
  }

  async function handleUpdateDevice(deviceId, patch) {
    try {
      await apiRequest(`/api/devices/${deviceId}`, {
        method: 'PATCH',
        body: JSON.stringify(patch),
      })
      await loadAll()
    } catch (err) {
      setError(err.message)
    }
  }

  async function handleJobAction(jobId, action) {
    try {
      await apiRequest(`/api/jobs/${jobId}/${action}`, { method: 'POST' })
      notify(`Trabajo #${jobId}: acción '${action}' aplicada`)
      await loadAll()
    } catch (err) {
      setError(err.message)
    }
  }

  async function handleDeleteJob(jobId) {
    if (!window.confirm(`¿Eliminar el registro #${jobId} de la grilla?`)) return
    try {
      await apiRequest(`/api/jobs/${jobId}`, { method: 'DELETE' })
      notify(`Registro #${jobId} eliminado de la grilla`)
      await loadAll()
    } catch (err) {
      setError(err.message)
    }
  }

  const stalledJobs = jobs.filter((j) => j.status === 'EN_PROGRESO' && j.agent_online === false)

  async function handlePauseStalledJobs() {
    if (!stalledJobs.length) return
    try {
      await Promise.all(stalledJobs.map((j) => apiRequest(`/api/jobs/${j.id}/pause`, { method: 'POST' })))
      notify(`Se pausaron ${stalledJobs.length} respaldos sin agente para liberar canales`)
      await loadAll()
    } catch (err) {
      setError(err.message)
    }
  }

  async function handleSaveSettings(e) {
    e.preventDefault()
    try {
      await apiRequest('/api/settings', {
        method: 'PATCH',
        body: JSON.stringify({
          min_free_disk_gb: Number(cfgForm.min_free_disk_gb),
          max_concurrent_jobs: Number(cfgForm.max_concurrent_jobs),
          default_bandwidth_mbps: Number(cfgForm.default_bandwidth_mbps),
          public_url: cfgForm.public_url,
        }),
      })
      notify('Configuración del servidor guardada')
      await loadAll()
    } catch (err) {
      setError(err.message)
    }
  }

  async function handleCreateUser(e) {
    e.preventDefault()
    try {
      await apiRequest('/api/users', {
        method: 'POST',
        body: JSON.stringify(newUser),
      })
      notify(`Usuario '${newUser.username}' creado`)
      setNewUser({ username: '', full_name: '', password: '', role: 'operador' })
      setUsers(await apiRequest('/api/users'))
    } catch (err) {
      setError(err.message)
    }
  }

  async function handleToggleUserStatus(u) {
    try {
      await apiRequest(`/api/users/${u.id}/status`, {
        method: 'PATCH',
        body: JSON.stringify({ is_active: !u.is_active }),
      })
      notify(`Usuario '${u.username}' ${u.is_active ? 'deshabilitado' : 'habilitado'}`)
      setUsers(await apiRequest('/api/users'))
    } catch (err) {
      setError(err.message)
    }
  }

  async function handleResetUserPassword(u) {
    const newPass = window.prompt(`Ingresa la nueva contraseña para '${u.username}' (mínimo 6 caracteres):`)
    if (!newPass) return
    if (newPass.length < 6) {
      setError('La contraseña debe tener al menos 6 caracteres')
      return
    }
    try {
      await apiRequest(`/api/users/${u.id}/reset-password`, {
        method: 'POST',
        body: JSON.stringify({ new_password: newPass }),
      })
      notify(`Contraseña de '${u.username}' restablecida correctamente`)
    } catch (err) {
      setError(err.message)
    }
  }

  if (!user) {
    return (
      <div className="login-shell">
        <div className="login-split">
          <div className="login-brand-pane">
            <div className="login-deco-1" />
            <div className="login-deco-2" />
            <div style={{ position: 'relative', zIndex: 2, marginTop: 8 }}>
              <img src="/logo.png" alt="Logo CMDS" className="login-logo-box" />
              <h1 style={{ margin: '0 0 4px', fontSize: 28, fontWeight: 800, color: '#fff' }}>CMDS</h1>
              <div style={{ fontSize: 14, color: '#dbeafe', fontWeight: 500 }}>
                Corporación Municipal de Desarrollo Social
              </div>
            </div>

            <div style={{ position: 'relative', zIndex: 2, margin: '24px 0', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 12 }}>
              <div className="login-pill">
                <ShieldCheck size={15} />
                Casa Central • Multi-VLAN
              </div>
              <p style={{ margin: 0, fontSize: 19, fontWeight: 800, lineHeight: 1.3, color: '#fff' }}>
                Sistema de Respaldo Centralizado CMDS
              </p>
              <span className="login-version">Versión v1.1</span>
            </div>

            <div style={{ position: 'relative', zIndex: 2, fontSize: 11, color: '#bfdbfe' }}>
              &copy; {new Date().getFullYear()} CMDS Antofagasta — Unidad de Tecnologías de la Información (TI).
            </div>
          </div>

          <form className="login-form-pane" onSubmit={handleLogin}>
            {error && (
              <div className="alert alert-danger" style={{ marginBottom: 18 }}>
                <AlertCircle size={17} style={{ flexShrink: 0, marginTop: 1 }} />
                <span>{error}</span>
              </div>
            )}

            <div className="form-group">
              <label htmlFor="username">Usuario Local</label>
              <div className="input-icon-wrap">
                <span className="input-icon-left">
                  <User size={16} />
                </span>
                <input
                  id="username"
                  className="input-with-icon"
                  value={loginUser}
                  onChange={(e) => setLoginUser(e.target.value)}
                  placeholder="Nombre de usuario"
                  required
                />
              </div>
            </div>

            <div className="form-group">
              <label htmlFor="password">Contraseña Segura</label>
              <div className="input-icon-wrap">
                <span className="input-icon-left">
                  <Lock size={16} />
                </span>
                <input
                  id="password"
                  className="input-with-icon"
                  type={showPass ? 'text' : 'password'}
                  value={loginPass}
                  onChange={(e) => setLoginPass(e.target.value)}
                  placeholder="••••••••••••"
                  required
                />
                <button
                  type="button"
                  className="input-icon-right"
                  onClick={() => setShowPass(!showPass)}
                >
                  {showPass ? <EyeOff size={16} /> : <Eye size={16} />}
                </button>
              </div>
            </div>

            <button
              className="btn btn-primary"
              style={{ width: '100%', justifyContent: 'center', padding: '11px 16px', marginTop: 6 }}
              type="submit"
            >
              Iniciar Sesión
            </button>
          </form>
        </div>
      </div>
    )
  }

  const disk = summary?.disk

  return (
    <div className="app-layout">
      <aside className="sidebar">
        <div className="sidebar-top">
          <div className="brand-header">
            <img src="/logo.png" alt="Logo CMDS" className="brand-logo-card" />
            <h1 className="brand-title">RESPALDOS CMDS</h1>
            <p className="brand-sub">Casa Central • Multi-VLAN</p>
            <div className="brand-pills">
              <span className="pill-version">v1.1</span>
              <span className="pill-db">
                <Database size={10} />
                SQLite Local
              </span>
            </div>

            <div className="operator-card">
              <div className="operator-head">
                <span className="operator-label">Operador Activo</span>
                <span className={`role-pill ${user.role === 'admin' ? 'role-pill-admin' : 'role-pill-op'}`}>
                  {user.role === 'admin' ? 'Administrador' : 'Operador TI'}
                </span>
              </div>
              <div style={{ fontSize: 12.5, fontWeight: 700, color: '#fff', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {user.full_name}
              </div>
              <div style={{ fontSize: 11, color: '#bfdbfe', fontFamily: 'Consolas, monospace' }}>
                {user.username}
              </div>
            </div>
          </div>

          <div className="nav-section-title">Gestión de Respaldos</div>
          <nav className="nav">
            <button className={tab === 'dashboard' ? 'active' : ''} onClick={() => setTab('dashboard')}>
              <LayoutDashboard size={16} />
              <span>Resumen General</span>
            </button>
            <button className={tab === 'devices' ? 'active' : ''} onClick={() => setTab('devices')}>
              <Monitor size={16} />
              <span>Equipos ({summary?.total_devices ?? 0})</span>
            </button>
            <button className={tab === 'jobs' ? 'active' : ''} onClick={() => setTab('jobs')}>
              <HardDrive size={16} />
              <span>Cola y Actas PDF ({jobs.length})</span>
            </button>

            <div className="nav-section-title">Configuración y Seguridad</div>
            <button className={tab === 'dataloss' ? 'active' : ''} onClick={() => setTab('dataloss')}>
              <TrendingDown size={16} />
              <span>Control de Variación</span>
            </button>
            <button className={tab === 'audit' ? 'active' : ''} onClick={() => setTab('audit')}>
              <ClipboardList size={16} />
              <span>Auditoría del Sistema</span>
            </button>
            {user.role === 'admin' && (
              <button className={tab === 'settings' ? 'active' : ''} onClick={() => setTab('settings')}>
                <Shield size={16} />
                <span>Configuración y Usuarios</span>
              </button>
            )}
          </nav>

          {disk && (
            <div className="sidebar-disk">
              <div style={{ fontWeight: 700, color: '#fff' }}>Almacenamiento Servidor</div>
              <div className="disk-bar">
                <div
                  className={`disk-bar-fill ${disk.safety_brake_active ? 'danger' : ''}`}
                  style={{ width: `${Math.min(100, disk.used_percent)}%` }}
                />
              </div>
              <div>
                Libre: <b>{disk.free_gb} GB</b> / {disk.total_gb} GB
              </div>
              <div style={{ color: '#bfdbfe', marginTop: 3 }}>
                Freno seguridad: {disk.min_free_disk_gb} GB
              </div>
            </div>
          )}
        </div>

        <div className="sidebar-footer">
          <button
            className="sidebar-btn sidebar-btn-teal"
            onClick={() => downloadWithAuth('/api/download/agent-bundle', 'CMDS-Agente-Portatil.zip')}
          >
            <Download size={14} />
            Descargar Agente (.zip)
          </button>
          <button className="sidebar-btn sidebar-btn-logout" onClick={handleLogout}>
            <LogOut size={14} />
            Cerrar Sesión
          </button>
        </div>
      </aside>

      <main className="main-content">
        <div className="topbar">
          <div>
            <h1>
              {tab === 'dashboard' && 'Panel de Control de Respaldos'}
              {tab === 'devices' && 'Inventario y Clasificación de Equipos'}
              {tab === 'jobs' && 'Cola de Respaldos y Actas de Custodia'}
              {tab === 'dataloss' && 'Control de Variación / Posible Borrado de Información'}
              {tab === 'audit' && 'Registro de Auditoría'}
              {tab === 'settings' && 'Configuración del Servidor y Usuarios'}
            </h1>
            <div className="topbar-sub">
              Corporación Municipal de Desarrollo Social de Antofagasta — Unidad de TI
            </div>
          </div>
          <div className="topbar-actions">
            <button className="btn btn-sm" onClick={loadAll}>
              <RefreshCw size={14} />
              Actualizar
            </button>
            <button
              className="btn btn-accent btn-sm"
              onClick={() => downloadWithAuth('/api/download/agent-bundle', 'CMDS-Agente-Portatil.zip')}
            >
              <Download size={14} />
              Descargar Agente Portátil (.zip)
            </button>
          </div>
        </div>

        {disk?.safety_brake_active && (
          <div className="alert alert-danger">
            <b>Freno de Seguridad Activo:</b> El espacio libre en el servidor ({disk.free_gb} GB) está por debajo
            del mínimo configurado ({disk.min_free_disk_gb} GB). Libera espacio o archiva lotes completados para
            reanudar la cola.
          </div>
        )}

        {summary && disk && summary.estimated_pending_gb > disk.free_gb && (
          <div className="alert alert-warning">
            <b>Alerta de Capacidad Estimada:</b> Los equipos registrados requieren aproximadamente{' '}
            <b>{summary.estimated_pending_gb} GB</b> y el disco actual dispone de <b>{disk.free_gb} GB</b> libres.
            Planifica el respaldo por lotes o prioriza el perfil <i>SOLO_ARCHIVOS</i> donde corresponda.
          </div>
        )}

        {stalledJobs.length > 0 && (
          <div className="alert alert-danger" style={{ alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <AlertCircle size={18} style={{ flexShrink: 0 }} />
              <span>
                <b>Alerta de canal bloqueado:</b> {stalledJobs.length} equipo(s) en <b>EN_PROGRESO</b> tienen el agente
                desconectado/apagado (<b>{stalledJobs.map((j) => j.hostname).join(', ')}</b>).
              </span>
            </div>
            <button className="btn btn-danger btn-sm" onClick={handlePauseStalledJobs}>
              Pausar desconectados y liberar canales
            </button>
          </div>
        )}

        {message && <div className="alert alert-success">{message}</div>}
        {error && <div className="alert alert-danger">{error}</div>}

        {tab === 'dashboard' && summary && (
          <>
            <div className="kpi-grid">
              <div className="kpi">
                <div className="kpi-label">Total Equipos</div>
                <div className="kpi-value">{summary.total_devices}</div>
                <div className="kpi-sub">Registrados por agente</div>
              </div>
              <div className="kpi kpi-slep">
                <div className="kpi-label">Traspaso SLEP</div>
                <div className="kpi-value" style={{ color: '#25969a' }}>
                  {summary.by_category.SLEP || 0}
                </div>
                <div className="kpi-sub">Clasificados SLEP</div>
              </div>
              <div className="kpi kpi-desv">
                <div className="kpi-label">Desvinculados</div>
                <div className="kpi-value" style={{ color: '#cf3861' }}>
                  {summary.by_category.DESVINCULADO || 0}
                </div>
                <div className="kpi-sub">Custodia / Auditoría</div>
              </div>
              <div className="kpi kpi-cont">
                <div className="kpi-label">Continúan CMDS</div>
                <div className="kpi-value" style={{ color: '#d98b06' }}>
                  {summary.by_category.CONTINUA || 0}
                </div>
                <div className="kpi-sub">Respaldo preventivo</div>
              </div>
              <div className="kpi kpi-ok">
                <div className="kpi-label">Respaldados (OK)</div>
                <div className="kpi-value" style={{ color: '#15803d' }}>
                  {summary.jobs_by_status.COMPLETADO || 0}
                </div>
                <div className="kpi-sub">{summary.total_backed_up_gb} GB verificados</div>
              </div>
            </div>

            <div className="dash-charts-grid">
              {disk && (() => {
                const total = Math.max(0.01, disk.total_gb)
                const backupGb = Math.min(disk.used_gb, summary.total_backed_up_gb || 0)
                const otherUsedGb = Math.max(0, Number((disk.used_gb - backupGb).toFixed(2)))
                const freeGb = Math.max(0, disk.free_gb)
                const r = 64
                const circ = 2 * Math.PI * r
                const backupLen = (backupGb / total) * circ
                const otherLen = (otherUsedGb / total) * circ
                const freeLen = (freeGb / total) * circ
                return (
                  <div className="card" style={{ marginBottom: 0 }}>
                    <h3 style={{ marginTop: 0, marginBottom: 14 }}>Uso de Almacenamiento del Servidor</h3>
                    <div className="donut-wrap">
                      <svg width="168" height="168" viewBox="0 0 168 168" aria-label="Gráfico de almacenamiento">
                        <circle cx="84" cy="84" r={r} fill="none" stroke="#e6eff6" strokeWidth="22" />
                        <circle
                          cx="84"
                          cy="84"
                          r={r}
                          fill="none"
                          stroke="#44babe"
                          strokeWidth="22"
                          strokeDasharray={`${freeLen} ${circ}`}
                          strokeDashoffset="0"
                          transform="rotate(-90 84 84)"
                        />
                        <circle
                          cx="84"
                          cy="84"
                          r={r}
                          fill="none"
                          stroke="#f7a516"
                          strokeWidth="22"
                          strokeDasharray={`${otherLen} ${circ}`}
                          strokeDashoffset={-freeLen}
                          transform="rotate(-90 84 84)"
                        />
                        <circle
                          cx="84"
                          cy="84"
                          r={r}
                          fill="none"
                          stroke="#006098"
                          strokeWidth="22"
                          strokeDasharray={`${backupLen} ${circ}`}
                          strokeDashoffset={-(freeLen + otherLen)}
                          transform="rotate(-90 84 84)"
                        />
                        <text x="84" y="80" textAnchor="middle" fontSize="22" fontWeight="800" fill="#002f4d">
                          {disk.used_percent}%
                        </text>
                        <text x="84" y="99" textAnchor="middle" fontSize="11" fill="#6e849e">
                          Ocupado
                        </text>
                      </svg>
                      <div className="donut-legend">
                        <div className="legend-item">
                          <span className="legend-left">
                            <span className="legend-dot" style={{ background: '#006098' }} />
                            Respaldos CMDS
                          </span>
                          <b>{backupGb} GB</b>
                        </div>
                        <div className="legend-item">
                          <span className="legend-left">
                            <span className="legend-dot" style={{ background: '#f7a516' }} />
                            Otros datos disco
                          </span>
                          <b>{otherUsedGb} GB</b>
                        </div>
                        <div className="legend-item">
                          <span className="legend-left">
                            <span className="legend-dot" style={{ background: '#44babe' }} />
                            Espacio Libre
                          </span>
                          <b>{freeGb} GB</b>
                        </div>
                        <div style={{ borderTop: '1px solid #dce6f0', paddingTop: 8, fontSize: 12, color: '#6e849e' }}>
                          Capacidad total: <b>{disk.total_gb} GB</b> • Pendiente est.:{' '}
                          <b>{summary.estimated_pending_gb} GB</b>
                        </div>
                      </div>
                    </div>
                  </div>
                )
              })()}

              <div className="card" style={{ marginBottom: 0 }}>
                <h3 style={{ marginTop: 0, marginBottom: 14 }}>Distribución de Equipos Registrados</h3>
                {[
                  { key: 'SLEP', label: 'Traspaso SLEP', color: '#44babe' },
                  { key: 'DESVINCULADO', label: 'Desvinculados', color: '#eb567e' },
                  { key: 'CONTINUA', label: 'Continúan CMDS', color: '#006098' },
                  { key: 'PENDIENTE', label: 'Pendientes de clasificar', color: '#f7a516' },
                ].map((item) => {
                  const count = summary.by_category[item.key] || 0
                  const pct = summary.total_devices ? Math.round((count / summary.total_devices) * 100) : 0
                  return (
                    <div className="cat-bar-row" key={item.key}>
                      <div className="cat-bar-head">
                        <span>{item.label}</span>
                        <b>
                          {count} ({pct}%)
                        </b>
                      </div>
                      <div className="cat-bar-track">
                        <div className="cat-bar-fill" style={{ width: `${pct}%`, background: item.color }} />
                      </div>
                    </div>
                  )
                })}
              </div>
            </div>

            <div className="card">
              <h3 style={{ marginTop: 0 }}>Cómo operar el Agente Portátil (Compatible con Sophos Intercept X)</h3>
              <ol style={{ lineHeight: 1.7, paddingLeft: 20, margin: 0 }}>
                <li>
                  Haz clic en <b>Descargar Agente Portátil (.zip)</b> en la esquina superior derecha. Ya viene
                  preconfigurado con la dirección de este servidor y el token de seguridad.
                </li>
                <li>
                  Copia la carpeta descomprimida a un pendrive o descárgala directamente en el equipo cliente.
                </li>
                <li>
                  Ejecuta <b>Iniciar-Respaldo.bat</b> (clic derecho → <i>Ejecutar como administrador</i> si harás
                  imagen completa o VSS).
                </li>
                <li>
                  El equipo aparecerá automáticamente en la pestaña <b>Equipos</b>, donde podrás clasificarlo
                  (<b>SLEP / Desvinculado / Continúa</b>) y lanzar su respaldo con generación automática de{' '}
                  <b>Acta PDF + SHA-256</b>.
                </li>
              </ol>
            </div>
          </>
        )}

        {tab === 'devices' && (
          <div className="card">
            <div className="toolbar">
              <input
                className="input"
                style={{ minWidth: 230, flex: '1 1 230px' }}
                placeholder="Buscar por equipo, usuario AD, depto, IP o VLAN..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
              <select value={filterCat} onChange={(e) => setFilterCat(e.target.value)} title="Filtrar por Categoría">
                <option value="">Categoría: Todas</option>
                <option value="PENDIENTE">Pendiente</option>
                <option value="SLEP">SLEP</option>
                <option value="DESVINCULADO">Desvinculado</option>
                <option value="CONTINUA">Continúa</option>
              </select>
              <select value={filterProfile} onChange={(e) => setFilterProfile(e.target.value)} title="Filtrar por Perfil">
                <option value="">Perfil: Todos</option>
                <option value="SOLO_ARCHIVOS">SOLO_ARCHIVOS</option>
                <option value="IMAGEN_COMPLETA">IMAGEN_COMPLETA</option>
                <option value="HIBRIDO">HIBRIDO</option>
              </select>
              <select
                value={filterLastBackup}
                onChange={(e) => setFilterLastBackup(e.target.value)}
                title="Filtrar por Último Respaldo"
              >
                <option value="">Último respaldo: Todos</option>
                <option value="SIN_RESPALDO">Sin respaldos</option>
                <option value="EN_COLA">EN_COLA</option>
                <option value="EN_PROGRESO">EN_PROGRESO</option>
                <option value="PAUSADO">PAUSADO</option>
                <option value="COMPLETADO">COMPLETADO</option>
                <option value="ERROR">ERROR</option>
                <option value="CANCELADO">CANCELADO</option>
              </select>
              <select
                value={filterOnline}
                onChange={(e) => setFilterOnline(e.target.value)}
                title="Filtrar por estado del Agente"
              >
                <option value="">Agente: Todos</option>
                <option value="ONLINE">En línea (Verde)</option>
                <option value="OFFLINE">Desconectado (Gris)</option>
              </select>
              {(search || filterCat || filterProfile || filterLastBackup || filterOnline) && (
                <button
                  className="btn btn-sm"
                  onClick={() => {
                    setSearch('')
                    setFilterCat('')
                    setFilterProfile('')
                    setFilterLastBackup('')
                    setFilterOnline('')
                  }}
                >
                  Limpiar filtros
                </button>
              )}
              <span style={{ fontSize: 12, color: '#64748b', marginLeft: 'auto' }}>
                Mostrando <b>{filteredDevices.length}</b> de <b>{devices.length}</b>
              </span>
              <button className="btn btn-sm btn-accent" onClick={exportDevicesExcel}>
                <FileSpreadsheet size={14} />
                Exportar Excel
              </button>
            </div>

            {selectedIds.length > 0 && (
              <div className="bulk-bar">
                <b>{selectedIds.length} seleccionados:</b>
                <select value={bulkCat} onChange={(e) => setBulkCat(e.target.value)}>
                  <option value="SLEP">SLEP</option>
                  <option value="DESVINCULADO">DESVINCULADO</option>
                  <option value="CONTINUA">CONTINUA</option>
                  <option value="PENDIENTE">PENDIENTE</option>
                </select>
                <select value={bulkProfile} onChange={(e) => setBulkProfile(e.target.value)}>
                  <option value="SOLO_ARCHIVOS">SOLO_ARCHIVOS</option>
                  <option value="IMAGEN_COMPLETA">IMAGEN_COMPLETA</option>
                  <option value="HIBRIDO">HIBRIDO</option>
                </select>
                <button className="btn btn-primary btn-sm" onClick={handleBulkClassify}>
                  Aplicar Clasificación
                </button>
                <button className="btn btn-accent btn-sm" onClick={() => handleStartBackups(selectedIds)}>
                  Iniciar Respaldo a Seleccionados
                </button>
              </div>
            )}

            <table>
              <thead>
                <tr>
                  <th>
                    <input
                      type="checkbox"
                      checked={filteredDevices.length > 0 && filteredDevices.every((d) => selectedIds.includes(d.id))}
                      onChange={toggleSelectAll}
                    />
                  </th>
                  <th className="sortable" onClick={() => toggleSort(setDevSort, devSort, 'hostname')}>
                    Equipo{sortIndicator(devSort, 'hostname')}
                  </th>
                  <th className="sortable" onClick={() => toggleSort(setDevSort, devSort, 'ip_address')}>
                    IP / VLAN{sortIndicator(devSort, 'ip_address')}
                  </th>
                  <th className="sortable" onClick={() => toggleSort(setDevSort, devSort, 'ad_user')}>
                    Usuario AD / Depto{sortIndicator(devSort, 'ad_user')}
                  </th>
                  <th className="sortable" onClick={() => toggleSort(setDevSort, devSort, 'estimated_files_gb')}>
                    Estimado{sortIndicator(devSort, 'estimated_files_gb')}
                  </th>
                  <th className="sortable" onClick={() => toggleSort(setDevSort, devSort, 'category')}>
                    Categoría{sortIndicator(devSort, 'category')}
                  </th>
                  <th className="sortable" onClick={() => toggleSort(setDevSort, devSort, 'backup_profile')}>
                    Perfil{sortIndicator(devSort, 'backup_profile')}
                  </th>
                  <th className="sortable" onClick={() => toggleSort(setDevSort, devSort, 'latest_job')}>
                    Último Respaldo{sortIndicator(devSort, 'latest_job')}
                  </th>
                  <th>Acción</th>
                </tr>
              </thead>
              <tbody>
                {filteredDevices.length === 0 ? (
                  <tr>
                    <td colSpan={9} style={{ textAlign: 'center', color: '#64748b', padding: 28 }}>
                      {devices.length === 0
                        ? 'Aún no hay equipos registrados. Ejecuta el agente portátil en un equipo cliente.'
                        : 'No hay equipos que coincidan con los filtros seleccionados.'}
                    </td>
                  </tr>
                ) : (
                  filteredDevices.map((d) => (
                    <tr key={d.id}>
                      <td>
                        <input
                          type="checkbox"
                          checked={selectedIds.includes(d.id)}
                          onChange={() => toggleSelect(d.id)}
                        />
                      </td>
                      <td>
                        <span className={`dot ${d.is_online ? 'dot-on' : 'dot-off'}`} />
                        <b>{d.hostname}</b>
                        <div style={{ fontSize: 11, color: '#64748b' }}>{d.os_version}</div>
                      </td>
                      <td className="mono">
                        {d.ip_address || '—'}
                        <div style={{ color: '#64748b' }}>{d.subnet_vlan || 'Sin VLAN'}</div>
                      </td>
                      <td>
                        <div>{d.ad_user || '—'}</div>
                        <div style={{ fontSize: 11, color: '#64748b' }}>{d.department}</div>
                      </td>
                      <td>
                        <div>
                          <b>Actual: {d.estimated_files_gb} GB</b>
                        </div>
                        <div style={{ fontSize: 11, color: '#64748b' }}>
                          Inicial: {d.initial_estimated_files_gb ?? d.estimated_files_gb} GB • Disco: {d.disk_used_gb} GB
                        </div>
                        {typeof d.disk_delta_gb === 'number' && d.disk_delta_gb <= -1.0 && (
                          <div style={{ fontSize: 11, fontWeight: 700, color: '#cf3861' }}>
                            ▼ {d.disk_delta_gb} GB desde registro inicial
                          </div>
                        )}
                      </td>
                      <td>
                        <select
                          value={d.category}
                          onChange={(e) => handleUpdateDevice(d.id, { category: e.target.value })}
                        >
                          <option value="PENDIENTE">PENDIENTE</option>
                          <option value="SLEP">SLEP</option>
                          <option value="DESVINCULADO">DESVINCULADO</option>
                          <option value="CONTINUA">CONTINUA</option>
                        </select>
                      </td>
                      <td>
                        <select
                          value={d.backup_profile}
                          onChange={(e) => handleUpdateDevice(d.id, { backup_profile: e.target.value })}
                        >
                          <option value="SOLO_ARCHIVOS">SOLO_ARCHIVOS</option>
                          <option value="IMAGEN_COMPLETA">IMAGEN_COMPLETA</option>
                          <option value="HIBRIDO">HIBRIDO</option>
                        </select>
                      </td>
                      <td>
                        {d.latest_job ? (
                          <span className={`badge badge-${d.latest_job.status}`}>{d.latest_job.status}</span>
                        ) : (
                          <span style={{ color: '#94a3b8' }}>Sin respaldos</span>
                        )}
                      </td>
                      <td>
                        <button className="btn btn-primary btn-sm" onClick={() => handleStartBackups([d.id])}>
                          Respaldar
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        )}

        {tab === 'jobs' && (
          <div className="card">
            <div className="toolbar">
              <input
                className="input"
                style={{ minWidth: 230, flex: '1 1 230px' }}
                placeholder="Buscar por equipo, usuario, depto o #ID..."
                value={jobSearch}
                onChange={(e) => setJobSearch(e.target.value)}
              />
              <select
                value={jobFilterCat}
                onChange={(e) => setJobFilterCat(e.target.value)}
                title="Filtrar por Categoría"
              >
                <option value="">Categoría: Todas</option>
                <option value="SLEP">Turquesa (SLEP)</option>
                <option value="DESVINCULADO">Magenta (Desvinculado)</option>
                <option value="CONTINUA">Azul (Continúa)</option>
                <option value="PENDIENTE">Ámbar (Pendiente)</option>
              </select>
              <select
                value={jobFilterProfile}
                onChange={(e) => setJobFilterProfile(e.target.value)}
                title="Filtrar por Perfil"
              >
                <option value="">Perfil: Todos</option>
                <option value="SOLO_ARCHIVOS">SOLO_ARCHIVOS</option>
                <option value="IMAGEN_COMPLETA">IMAGEN_COMPLETA</option>
                <option value="HIBRIDO">HIBRIDO</option>
              </select>
              <select
                value={jobFilterStatus}
                onChange={(e) => setJobFilterStatus(e.target.value)}
                title="Filtrar por Estado"
              >
                <option value="">Estado: Todos</option>
                <option value="EN_COLA">EN_COLA</option>
                <option value="EN_PROGRESO">EN_PROGRESO</option>
                <option value="PAUSADO">PAUSADO</option>
                <option value="COMPLETADO">COMPLETADO</option>
                <option value="ERROR">ERROR</option>
                <option value="CANCELADO">CANCELADO</option>
              </select>
              <select
                value={jobFilterOnline}
                onChange={(e) => setJobFilterOnline(e.target.value)}
                title="Filtrar por estado del Agente"
              >
                <option value="">Agente: Todos</option>
                <option value="ONLINE">En línea (Verde)</option>
                <option value="OFFLINE">Desconectado (Gris)</option>
              </select>
              {(jobSearch || jobFilterCat || jobFilterProfile || jobFilterStatus || jobFilterOnline) && (
                <button
                  className="btn btn-sm"
                  onClick={() => {
                    setJobSearch('')
                    setJobFilterCat('')
                    setJobFilterProfile('')
                    setJobFilterStatus('')
                    setJobFilterOnline('')
                  }}
                >
                  Limpiar filtros
                </button>
              )}
              <span style={{ fontSize: 12, color: '#64748b', marginLeft: 'auto' }}>
                Mostrando <b>{filteredJobs.length}</b> de <b>{jobs.length}</b>
              </span>
              <button className="btn btn-sm btn-accent" onClick={exportJobsExcel}>
                <FileSpreadsheet size={14} />
                Exportar Excel
              </button>
            </div>

            <table>
              <thead>
                <tr>
                  <th className="sortable" onClick={() => toggleSort(setJobSort, jobSort, 'id')}>
                    ID{sortIndicator(jobSort, 'id')}
                  </th>
                  <th className="sortable" onClick={() => toggleSort(setJobSort, jobSort, 'hostname')}>
                    Equipo / Usuario{sortIndicator(jobSort, 'hostname')}
                  </th>
                  <th className="sortable" onClick={() => toggleSort(setJobSort, jobSort, 'category_snapshot')}>
                    Categoría{sortIndicator(jobSort, 'category_snapshot')}
                  </th>
                  <th className="sortable" onClick={() => toggleSort(setJobSort, jobSort, 'profile')}>
                    Perfil{sortIndicator(jobSort, 'profile')}
                  </th>
                  <th className="sortable" onClick={() => toggleSort(setJobSort, jobSort, 'status')}>
                    Estado{sortIndicator(jobSort, 'status')}
                  </th>
                  <th className="sortable" onClick={() => toggleSort(setJobSort, jobSort, 'progress_percent')}>
                    Progreso{sortIndicator(jobSort, 'progress_percent')}
                  </th>
                  <th className="sortable" onClick={() => toggleSort(setJobSort, jobSort, 'uploaded_bytes')}>
                    Transferido / Total{sortIndicator(jobSort, 'uploaded_bytes')}
                  </th>
                  <th>Paquete en Curso</th>
                  <th>SHA-256 / Acta</th>
                  <th>Control</th>
                </tr>
              </thead>
              <tbody>
                {filteredJobs.length === 0 ? (
                  <tr>
                    <td colSpan={10} style={{ textAlign: 'center', color: '#64748b', padding: 28 }}>
                      {jobs.length === 0
                        ? 'No hay trabajos de respaldo en cola o finalizados.'
                        : 'No hay respaldos que coincidan con los filtros seleccionados.'}
                    </td>
                  </tr>
                ) : (
                  filteredJobs.map((j) => {
                    const isStalled = j.status === 'EN_PROGRESO' && j.agent_online === false
                    return (
                    <tr key={j.id} style={isStalled ? { background: 'rgba(235, 86, 127, 0.06)' } : undefined}>
                      <td>#{j.id}</td>
                      <td>
                        <span className={`dot ${j.agent_online ? 'dot-on' : 'dot-off'}`} title={j.agent_online ? 'Agente en línea' : 'Agente desconectado'} />
                        <b>{j.hostname}</b>
                        <div style={{ fontSize: 11, color: '#64748b' }}>
                          {j.ad_user} • {j.department}
                        </div>
                      </td>
                      <td>
                        <span
                          className={`cat-swatch cat-swatch-${j.category_snapshot}`}
                          aria-label={j.category_snapshot}
                        />
                      </td>
                      <td>{j.profile}</td>
                      <td>
                        <span className={`badge badge-${j.status}`}>{j.status}</span>
                        {isStalled && (
                          <div style={{ marginTop: 4 }}>
                            <span className="badge badge-ERROR">
                              SIN AGENTE {typeof j.minutes_since_seen === 'number' ? `(${j.minutes_since_seen}m)` : ''}
                            </span>
                          </div>
                        )}
                        {j.error_message && (
                          <div style={{ fontSize: 11, color: '#b91c1c', maxWidth: 200 }}>{j.error_message}</div>
                        )}
                      </td>
                      <td>
                        <div className="progress-track">
                          <div className="progress-fill" style={{ width: `${j.progress_percent}%` }} />
                        </div>
                        <span>{j.progress_percent}%</span>
                      </td>
                      <td>
                        <b>{formatBytes(j.uploaded_bytes)}</b>
                        {' / '}
                        <span>{formatBytes(j.display_total_bytes || j.total_bytes)}</span>
                        <div style={{ fontSize: 11, color: '#64748b' }}>
                          {j.completed_packages ?? j.files_count} paq. ok {j.status === 'EN_PROGRESO' ? '(estimado)' : ''}
                        </div>
                      </td>
                      <td>
                        {j.status === 'EN_PROGRESO' && j.current_package ? (
                          <div>
                            <div className="mono" style={{ fontWeight: 700, color: '#016098', maxWidth: 185, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }} title={j.current_package}>
                              {j.current_package}
                            </div>
                            <div style={{ fontSize: 11, color: '#64748b' }}>
                              Bloques: <b>{j.current_pkg_chunks_done}/{j.current_pkg_chunks_total}</b>
                            </div>
                          </div>
                        ) : j.status === 'COMPLETADO' ? (
                          <span style={{ fontSize: 12, color: '#15803d', fontWeight: 600 }}>
                            {j.completed_packages ?? j.files_count} paq. verificados
                          </span>
                        ) : (
                          <span style={{ color: '#94a3b8' }}>—</span>
                        )}
                      </td>
                      <td className="mono">
                        {j.manifest_sha256 ? `${j.manifest_sha256.slice(0, 14)}...` : '—'}
                        {j.has_acta && (
                          <div style={{ marginTop: 4 }}>
                            <button
                              className="btn btn-accent btn-sm"
                              onClick={() => downloadWithAuth(`/api/jobs/${j.id}/acta`, `${j.acta_code}.pdf`)}
                            >
                              Acta PDF
                            </button>
                          </div>
                        )}
                      </td>
                      <td>
                        <div style={{ display: 'flex', gap: 4 }}>
                          {(j.status === 'EN_COLA' || j.status === 'EN_PROGRESO') && (
                            <button className="btn btn-sm" onClick={() => handleJobAction(j.id, 'pause')}>
                              Pausar
                            </button>
                          )}
                          {(j.status === 'PAUSADO' || j.status === 'ERROR') && (
                            <button className="btn btn-sm" onClick={() => handleJobAction(j.id, 'resume')}>
                              Reanudar
                            </button>
                          )}
                          {j.status !== 'COMPLETADO' && j.status !== 'CANCELADO' && (
                            <button className="btn btn-danger btn-sm" onClick={() => handleJobAction(j.id, 'cancel')}>
                              Cancelar
                            </button>
                          )}
                          {(j.status === 'CANCELADO' || j.status === 'ERROR') && (
                            <button className="btn btn-sm" onClick={() => handleDeleteJob(j.id)}>
                              Eliminar
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                    )
                  })
                )}
              </tbody>
            </table>
          </div>
        )}

        {tab === 'dataloss' && (
          <>
            <div className="kpi-grid">
              <div className="kpi kpi-desv">
                <div className="kpi-label">Equipos en Reporte</div>
                <div className="kpi-value" style={{ color: '#cf3861' }}>
                  {filteredLossItems.length}
                </div>
                <div className="kpi-sub">Con reducción ≥ {lossMinDrop} GB</div>
              </div>
              <div className="kpi kpi-cont">
                <div className="kpi-label">Total Reducido</div>
                <div className="kpi-value">
                  {filteredLossItems.reduce((acc, r) => acc + (r.drop_gb || 0), 0).toFixed(2)} GB
                </div>
                <div className="kpi-sub">Diferencia acumulada en disco C:</div>
              </div>
              <div className="kpi">
                <div className="kpi-label">Mayor Reducción</div>
                <div className="kpi-value" style={{ color: '#cf3861' }}>
                  {filteredLossItems.length ? `${filteredLossItems[0].drop_gb} GB` : '0 GB'}
                </div>
                <div className="kpi-sub">
                  {filteredLossItems.length ? filteredLossItems[0].hostname : 'Sin variaciones'}
                </div>
              </div>
            </div>

            <div className="card">
              <div className="toolbar">
                <input
                  className="input"
                  style={{ minWidth: 220, flex: '1 1 220px' }}
                  placeholder="Buscar por equipo, usuario, depto o VLAN..."
                  value={lossSearch}
                  onChange={(e) => setLossSearch(e.target.value)}
                />
                <select value={lossMinDrop} onChange={(e) => setLossMinDrop(Number(e.target.value))}>
                  <option value={0}>Mostrar: Todos los equipos</option>
                  <option value={0.5}>Reducción ≥ 0.5 GB</option>
                  <option value={1}>Reducción ≥ 1 GB</option>
                  <option value={5}>Reducción ≥ 5 GB</option>
                  <option value={20}>Reducción ≥ 20 GB</option>
                </select>
                <select value={lossCat} onChange={(e) => setLossCat(e.target.value)}>
                  <option value="">Categoría: Todas</option>
                  <option value="SLEP">SLEP</option>
                  <option value="DESVINCULADO">Desvinculado</option>
                  <option value="CONTINUA">Continúa</option>
                  <option value="PENDIENTE">Pendiente</option>
                </select>
                <button className="btn btn-sm btn-accent" onClick={exportDataLossExcel}>
                  <FileSpreadsheet size={14} />
                  Exportar Excel (.xlsx)
                </button>
                <button
                  className="btn btn-sm btn-primary"
                  onClick={() =>
                    downloadWithAuth(
                      `/api/reports/data-loss/pdf?min_drop_gb=${lossMinDrop}`,
                      `Reporte_Variacion_CMDS.pdf`
                    )
                  }
                >
                  <FileText size={14} />
                  Reporte PDF
                </button>
              </div>

              <table>
                <thead>
                  <tr>
                    <th>Equipo / VLAN</th>
                    <th>Usuario AD / Depto</th>
                    <th>Categoría</th>
                    <th>Disco Inicial</th>
                    <th>Disco Actual</th>
                    <th>Variación</th>
                    <th>Estado Respaldo</th>
                    <th>Última Medición</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredLossItems.length === 0 ? (
                    <tr>
                      <td colSpan={8} style={{ textAlign: 'center', color: '#64748b', padding: 28 }}>
                        No se detectan equipos con reducción ≥ {lossMinDrop} GB.
                      </td>
                    </tr>
                  ) : (
                    filteredLossItems.map((r) => (
                      <tr key={r.id} style={r.drop_gb >= 5 ? { background: 'rgba(235, 86, 127, 0.05)' } : undefined}>
                        <td>
                          <b>{r.hostname}</b>
                          <div className="mono" style={{ fontSize: 11, color: '#64748b' }}>
                            {r.ip_address || '—'} • {r.subnet_vlan || '—'}
                          </div>
                        </td>
                        <td>
                          <div>{r.ad_user || '—'}</div>
                          <div style={{ fontSize: 11, color: '#64748b' }}>{r.department}</div>
                        </td>
                        <td>
                          <span className={`cat-swatch cat-swatch-${r.category}`} aria-label={r.category} />
                        </td>
                        <td>{r.initial_disk_used_gb} GB</td>
                        <td>
                          <b>{r.disk_used_gb} GB</b>
                        </td>
                        <td>
                          <span style={{ fontWeight: 700, color: r.disk_delta_gb <= -1 ? '#cf3861' : '#15803d' }}>
                            {r.disk_delta_gb > 0 ? `+${r.disk_delta_gb}` : r.disk_delta_gb} GB
                          </span>
                          {r.drop_percent > 0 && (
                            <div style={{ fontSize: 11, color: '#cf3861' }}>▼ -{r.drop_percent}%</div>
                          )}
                        </td>
                        <td>
                          <span className={`badge badge-${r.latest_job_status}`}>{r.latest_job_status}</span>
                        </td>
                        <td className="mono" style={{ fontSize: 11 }}>
                          {r.last_seen ? r.last_seen.replace('T', ' ').slice(0, 19) : '—'}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </>
        )}

        {tab === 'audit' && (
          <div className="card">
            <table>
              <thead>
                <tr>
                  <th>Fecha (UTC)</th>
                  <th>Actor</th>
                  <th>Acción</th>
                  <th>Objetivo</th>
                  <th>Detalle</th>
                </tr>
              </thead>
              <tbody>
                {audit.map((a) => (
                  <tr key={a.id}>
                    <td className="mono">{a.created_at?.replace('T', ' ').slice(0, 19)}</td>
                    <td>{a.actor}</td>
                    <td>
                      <b>{a.action}</b>
                    </td>
                    <td>{a.target}</td>
                    <td style={{ color: '#475569' }}>{a.details}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {tab === 'settings' && user.role === 'admin' && (
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 18 }}>
            <form className="card" onSubmit={handleSaveSettings}>
              <h3 style={{ marginTop: 0 }}>Parámetros del Servidor</h3>
              <div className="form-group">
                <label>URL Pública del Servidor (para el Agente Portátil)</label>
                <input
                  className="input"
                  value={cfgForm.public_url}
                  onChange={(e) => setCfgForm({ ...cfgForm, public_url: e.target.value })}
                />
              </div>
              <div className="form-group">
                <label>Freno de Seguridad de Disco (GB mínimos libres)</label>
                <input
                  className="input"
                  type="number"
                  value={cfgForm.min_free_disk_gb}
                  onChange={(e) => setCfgForm({ ...cfgForm, min_free_disk_gb: e.target.value })}
                />
              </div>
              <div className="form-group">
                <label>Máximo de Equipos Subiendo Simultáneamente</label>
                <input
                  className="input"
                  type="number"
                  value={cfgForm.max_concurrent_jobs}
                  onChange={(e) => setCfgForm({ ...cfgForm, max_concurrent_jobs: e.target.value })}
                />
              </div>
              <div className="form-group">
                <label>Límite de Ancho de Banda por Agente (MB/s)</label>
                <input
                  className="input"
                  type="number"
                  value={cfgForm.default_bandwidth_mbps}
                  onChange={(e) => setCfgForm({ ...cfgForm, default_bandwidth_mbps: e.target.value })}
                />
              </div>
              <button className="btn btn-primary" type="submit">
                Guardar Parámetros
              </button>
            </form>

            <div className="card">
              <h3 style={{ marginTop: 0 }}>Usuarios Locales del Panel</h3>
              <form onSubmit={handleCreateUser} style={{ marginBottom: 16 }}>
                <div className="form-group">
                  <label>Usuario</label>
                  <input
                    className="input"
                    value={newUser.username}
                    onChange={(e) => setNewUser({ ...newUser, username: e.target.value })}
                    required
                  />
                </div>
                <div className="form-group">
                  <label>Nombre Completo</label>
                  <input
                    className="input"
                    value={newUser.full_name}
                    onChange={(e) => setNewUser({ ...newUser, full_name: e.target.value })}
                    required
                  />
                </div>
                <div className="form-group">
                  <label>Contraseña</label>
                  <input
                    className="input"
                    type="password"
                    value={newUser.password}
                    onChange={(e) => setNewUser({ ...newUser, password: e.target.value })}
                    required
                  />
                </div>
                <div className="form-group">
                  <label>Rol</label>
                  <select
                    value={newUser.role}
                    onChange={(e) => setNewUser({ ...newUser, role: e.target.value })}
                  >
                    <option value="operador">Operador TI</option>
                    <option value="admin">Administrador</option>
                  </select>
                </div>
                <button className="btn btn-accent" type="submit">
                  Crear Usuario
                </button>
              </form>

              <table>
                <thead>
                  <tr>
                    <th>Usuario</th>
                    <th>Nombre</th>
                    <th>Rol</th>
                    <th>Estado</th>
                    <th>Acciones</th>
                  </tr>
                </thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td>
                        <b>{u.username}</b>
                      </td>
                      <td>{u.full_name}</td>
                      <td>{u.role}</td>
                      <td>
                        <span className={`badge ${u.is_active ? 'badge-COMPLETADO' : 'badge-ERROR'}`}>
                          {u.is_active ? 'Activo' : 'Deshabilitado'}
                        </span>
                      </td>
                      <td>
                        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() => handleResetUserPassword(u)}
                          >
                            Resetear Clave
                          </button>
                          {u.id !== user.id && (
                            <button
                              type="button"
                              className={`btn btn-sm ${u.is_active ? 'btn-danger' : 'btn-accent'}`}
                              onClick={() => handleToggleUserStatus(u)}
                            >
                              {u.is_active ? 'Deshabilitar' : 'Habilitar'}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </main>
    </div>
  )
}
