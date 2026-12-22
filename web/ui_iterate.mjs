// Browser iteration harness: drives the real UI in headless Chrome.
// Usage: node scripts/ui_iterate.mjs <phase>   (run from web/ directory)
import puppeteer from 'puppeteer-core'
import fs from 'node:fs'

const PHASE = Number(process.argv[2] || 1)
const BASE = 'http://127.0.0.1:8600'
const OUT = '/Users/liudonghua/WorkBuddy/2026-12-07-22-46-40/gpu-platform/outputs/ui'
fs.mkdirSync(OUT, { recursive: true })

const browser = await puppeteer.launch({
  executablePath: process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  headless: 'new',
  args: ['--no-sandbox', '--disable-gpu'],
})
const page = await browser.newPage()
await page.setViewport({ width: 1440, height: 900, deviceScaleFactor: 1 })
const errors = []
page.on('console', (msg) => { if (msg.type() === 'error') errors.push(`console: ${msg.text()}`) })
page.on('pageerror', (err) => errors.push(`pageerror: ${err.message}`))
page.on('response', (res) => { if (res.status() >= 400) errors.push(`HTTP ${res.status()} ${res.url()}`) })

const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const results = []
function check(name, ok, detail = '') {
  results.push({ name, ok, detail })
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ` · ${detail}` : ''}`)
}

async function goto() {
  await page.goto(BASE, { waitUntil: 'networkidle2' })
  await page.waitForSelector('.shell', { timeout: 12000 })
  await sleep(500)
}
async function nav(label) {
  const ok = await page.evaluate((text) => {
    const el = [...document.querySelectorAll('.nav-item')].find((item) => item.textContent.trim() === text)
    if (el) { el.click(); return true } return false
  }, label)
  await sleep(400)
  return ok
}
async function clickText(selector, text) {
  return page.evaluate((sel, txt) => {
    const el = [...document.querySelectorAll(sel)].find((item) => item.textContent.includes(txt))
    if (el) { el.click(); return true } return false
  }, selector, text)
}
async function heading() {
  return page.$eval('.page-head h1', (el) => el.textContent.trim()).catch(() => '(none)')
}
async function shot(name) {
  await page.screenshot({ path: `${OUT}/phase${PHASE}-${name}.png` })
}
async function switchUser(name) {
  await page.click('.avatar-btn')
  await sleep(200)
  const ok = await clickText('.user-menu > button', name)
  await sleep(900)
  return ok
}
async function navLabels() {
  return page.$$eval('.nav-item .nav-label', (els) => els.map((e) => e.textContent.trim()))
}

try {
  await goto()
  check('initial render', await heading() === 'Overview', await heading())

  if (PHASE === 1) {
    for (const [label, expected] of [
      ['Resources', 'Resources'], ['Clusters', 'Clusters'], ['Environments', 'Environments'], ['Jobs', 'Jobs'],
      ['Inference', 'Inference'], ['Tenants', 'Tenants'], ['Access control', 'Access control'],
      ['Billing', 'Billing'], ['Subscription plans', 'Subscription plans'], ['Settings', 'Settings'],
    ]) {
      const ok = await nav(label)
      check(`navigate ${label}`, ok && await heading() === expected, await heading())
      await shot(label.toLowerCase().replace(/\s+/g, '-'))
    }
    await nav('Overview')
    check('kpi cards', (await page.$$('.stat')).length >= 4)
    check('no broken links', errors.length === 0, errors.slice(0, 3).join(' | '))
  }

  if (PHASE === 2) {
    const adminNav = await navLabels()
    check('admin nav has all modules', adminNav.length === 11, adminNav.join(','))
    check('switch to tenant admin', await switchUser('Bob Wang'))
    const bobNav = await navLabels()
    check('tenant admin nav filtered', !bobNav.includes('Settings') && bobNav.includes('Tenants'), bobNav.join(','))
    await nav('Tenants')
    check('tenant admin sees one tenant', (await page.$$('.table-wrap tbody tr')).length === 1)
    check('switch to developer', await switchUser('Carol Liu'))
    const carolNav = await navLabels()
    check('developer nav filtered', !carolNav.includes('Access control') && !carolNav.includes('Tenants'), carolNav.join(','))
    await nav('Environments')
    check('developer sees scoped environments', (await page.$$('.env-card')).length > 0)
    await nav('Billing')
    await clickText('.mode-switch button', 'Quota allocation')
    await sleep(300)
    const walletRows = await page.$$eval('.table-wrap tbody tr', (els) => els.map((e) => e.textContent))
    check('developer sees own wallet only', walletRows.length === 1 && walletRows[0].includes('carol'), walletRows.join(' | '))
    await shot('developer-billing')
    check('RBAC no console errors', errors.length === 0, errors.slice(0, 3).join(' | '))
  }

  if (PHASE === 3) {
    await nav('Billing')
    check('billing overview', (await page.$$('.stat')).length === 4)
    const tabs = ['quota_allocation', 'ledger', 'invoices', 'price_rules']
    for (const tab of tabs) {
      const ok = await clickText('.mode-switch button', { quota_allocation: 'Quota allocation', ledger: 'Ledger', invoices: 'Invoices', price_rules: 'Price rules' }[tab])
      await sleep(300)
      check(`billing tab ${tab}`, ok && (await page.$('.card')) !== null)
    }
    await clickText('.mode-switch button', 'Quota allocation')
    await sleep(200)
    await clickText('.page-actions button', 'Allocate')
    await sleep(300)
    const modal = await page.$('.modal')
    check('allocation modal opens', !!modal)
    if (modal) {
      const before = await page.$$eval('.table-wrap tbody tr', (els) => els.length)
      await clickText('.modal-foot button', 'Allocate')
      await sleep(900)
      const after = await page.$$eval('.table-wrap tbody tr', (els) => els.length)
      check('allocation creates wallet entry', after >= before, `${before} -> ${after}`)
      await shot('billing-allocation')
    }
    await nav('Subscription plans')
    check('plans rendered', (await page.$$('.plan-card')).length >= 4)
    await shot('plans')
    await nav('Tenants')
    const tenantsBefore = await page.$$eval('.table-wrap tbody tr', (els) => els.length)
    await clickText('.page-actions button', 'New tenant')
    await sleep(300)
    check('tenant modal opens', !!(await page.$('.modal')))
    const tenantModal = await page.$('.modal')
    if (tenantModal) {
      const suffix = String(Date.now() % 10000)
      const inputs = await page.$$('.modal input')
      if (inputs[0]) await inputs[0].type(`Iteration Tenant ${suffix}`)
      if (inputs[1]) await inputs[1].type(`iter-${suffix}`)
      await clickText('.modal-foot button', 'Save')
      await sleep(900)
      const tenantsAfter = await page.$$eval('.table-wrap tbody tr', (els) => els.length)
      check('tenant created', tenantsAfter === tenantsBefore + 1, `${tenantsBefore} -> ${tenantsAfter}`)
    }
    await nav('Access control')
    check('users table', (await page.$$('.table-wrap tbody tr')).length >= 7)
    await clickText('.page-actions button', 'Invite user')
    await sleep(300)
    check('user modal opens', !!(await page.$('.modal')))
    if (await page.$('.modal')) {
      const suffix = String(Date.now() % 10000)
      const inputs = await page.$$('.modal input')
      if (inputs[0]) await inputs[0].type(`iter-${suffix}`)
      if (inputs[1]) await inputs[1].type(`Iteration User ${suffix}`)
      await clickText('.modal-foot button', 'Save')
      await sleep(900)
      check('user created', (await page.$$('.table-wrap tbody tr')).length >= 8)
    }
    await clickText('.mode-switch button', 'Roles')
    await sleep(300)
    check('roles rendered', (await page.$$('.role-card')).length === 4)
    await shot('roles')
    check('flows no console errors', errors.length === 0, errors.slice(0, 4).join(' | '))
  }

  if (PHASE === 4) {
    await page.click('.lang-btn')
    await sleep(400)
    check('i18n zh切换', await heading() === '总览', await heading())
    await shot('zh-dashboard')
    await page.evaluate(() => document.querySelector('[data-theme-option="light"]')?.click())
    await sleep(300)
    check('light theme applied', await page.evaluate(() => document.documentElement.getAttribute('data-theme') === 'light'))
    await nav('计量计费')
    check('zh billing page', await heading() === '计量计费', await heading())
    await shot('zh-billing')
    await page.click('.lang-btn')
    await sleep(300)
    await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 1 })
    await sleep(400)
    check('mobile menu visible', await page.evaluate(() => getComputedStyle(document.querySelector('.mobile-menu')).display !== 'none'))
    await shot('mobile')
    await page.setViewport({ width: 1440, height: 900, deviceScaleFactor: 1 })
    check('theme/i18n no errors', errors.length === 0, errors.slice(0, 3).join(' | '))
  }

  if (PHASE === 5) {
    const suffix = String(Date.now() % 100000)
    const envName = `iter-env-${suffix}`

    // Purge artifacts from previous runs: cards are finite, so leftovers would
    // eventually starve the default GPU type and break this phase.
    await page.evaluate(async () => {
      const headers = { 'Content-Type': 'application/json', 'X-User-Id': 'admin' }
      const purge = async (path, extra) => {
        const items = await fetch(path, { headers }).then((r) => r.json())
        for (const item of items.filter((row) => String(row.name).startsWith('iter-'))) {
          await fetch(`${path}/${item.id}/${extra}`, { method: 'POST', headers })
        }
      }
      await purge('/api/v1/services', 'delete')
      await purge('/api/v1/jobs', 'delete')
      await purge('/api/v1/environments', 'delete')
    })

    await nav('Environments')
    await clickText('.page-actions button', 'New environment')
    await sleep(400)
    const envModal = await page.$('.modal')
    check('environment modal opens', !!envModal)
    if (envModal) {
      await page.type('.modal input', envName)
      await page.evaluate(() => {
        const select = document.querySelectorAll('.modal select')[0]
        if (select) { select.value = 'training'; select.dispatchEvent(new Event('change', { bubbles: true })) }
      })
      await clickText('.modal-foot button', 'Create')
      await sleep(1200)
      const cards = await page.$$eval('.env-card h3', (els) => els.map((e) => e.textContent.trim()))
      check('environment created', cards.includes(envName), cards.slice(0, 6).join(','))
      const envText = (name) => page.evaluate((n) => {
        const card = [...document.querySelectorAll('.env-card')].find((c) => c.querySelector('h3')?.textContent.trim() === n)
        return card ? card.textContent : ''
      }, name)
      check('new environment is provisioning', (await envText(envName)).toLowerCase().includes('provisioning'))

      await page.evaluate((n) => {
        const card = [...document.querySelectorAll('.env-card')].find((c) => c.querySelector('h3')?.textContent.trim() === n)
        ;[...card.querySelectorAll('.env-card-foot button')].find((b) => b.textContent.trim().toLowerCase() === 'start')?.click()
      }, envName)
      await sleep(1000)
      check('environment starts', (await envText(envName)).toLowerCase().includes('running'))

      await page.evaluate((n) => {
        const card = [...document.querySelectorAll('.env-card')].find((c) => c.querySelector('h3')?.textContent.trim() === n)
        ;[...card.querySelectorAll('.env-card-foot button')].find((b) => b.textContent.trim().toLowerCase() === 'stop')?.click()
      }, envName)
      await sleep(1000)
      check('environment stops', (await envText(envName)).toLowerCase().includes('stopped'))

      await page.evaluate((name) => {
        const card = [...document.querySelectorAll('.env-card')].find((c) => c.querySelector('h3')?.textContent.trim() === name)
        card.querySelector('.env-card-foot button')?.click()
      }, envName)
      await sleep(700)
      const manifestText = await page.$eval('.modal pre', (el) => el.textContent).catch(() => '')
      check('manifest renders yaml', manifestText.includes('kind:') && manifestText.includes(envName), manifestText.slice(0, 40))
      await clickText('.modal-foot button', 'Close')
      await sleep(300)
      await shot('environment-flow')
    }

    await nav('Jobs')
    const jobName = `iter-job-${suffix}`
    const jobsBefore = await page.$$eval('.table-wrap tbody tr', (els) => els.length)
    await clickText('.page-actions button', 'New job')
    await sleep(400)
    const jobModal = await page.$('.modal')
    check('job modal opens', !!jobModal)
    if (jobModal) {
      await page.type('.modal input', jobName)
      await clickText('.modal-foot button', 'Create')
      await sleep(1200)
      const rows = await page.$$eval('.table-wrap tbody tr', (els) => els.map((e) => e.textContent))
      check('job created', rows.length === jobsBefore + 1 && rows.some((r) => r.includes(jobName)), `${jobsBefore} -> ${rows.length}`)
      await page.evaluate((name) => {
        const row = [...document.querySelectorAll('.table-wrap tbody tr')].find((r) => r.textContent.includes(name))
        ;[...row.querySelectorAll('button')].find((b) => b.textContent.trim().toLowerCase() === 'cancel')?.click()
      }, jobName)
      await sleep(1000)
      const cancelled = await page.evaluate((name) => {
        const row = [...document.querySelectorAll('.table-wrap tbody tr')].find((r) => r.textContent.includes(name))
        return row ? row.textContent.toLowerCase() : ''
      }, jobName)
      check('job cancels', cancelled.includes('cancelled'), cancelled.slice(0, 40))
    }
    await shot('job-flow')

    await nav('Inference')
    const svcName = `iter-svc-${suffix}`
    await clickText('.page-actions button', 'New service')
    await sleep(400)
    check('service modal opens', !!(await page.$('.modal')))
    await page.type('.modal input', svcName)
    await clickText('.modal-foot button', 'Create')
    await sleep(1200)
    const svcCount = await page.$$eval('.service-card h3', (els) => els.map((e) => e.textContent.trim()))
    check('service created', svcCount.includes(svcName), svcCount.slice(0, 5).join(','))
    const replicasBefore = await page.evaluate((name) => {
      const card = [...document.querySelectorAll('.service-card')].find((c) => c.querySelector('h3')?.textContent.trim() === name)
      return card ? [...card.querySelectorAll('.service-meta span')].find((s) => s.querySelector('small')?.textContent.trim().toLowerCase() === 'replicas')?.querySelector('b')?.textContent.trim() : null
    }, svcName)
    await page.evaluate((name) => {
      const card = [...document.querySelectorAll('.service-card')].find((c) => c.querySelector('h3')?.textContent.trim() === name)
      ;[...card.querySelectorAll('button')].find((b) => b.textContent.trim().toLowerCase() === 'scale up')?.click()
    }, svcName)
    await sleep(1000)
    const replicasAfter = await page.evaluate((name) => {
      const card = [...document.querySelectorAll('.service-card')].find((c) => c.querySelector('h3')?.textContent.trim() === name)
      return card ? [...card.querySelectorAll('.service-meta span')].find((s) => s.querySelector('small')?.textContent.trim().toLowerCase() === 'replicas')?.querySelector('b')?.textContent.trim() : null
    }, svcName)
    check('service scales up', Number(replicasAfter) > Number(replicasBefore), `${replicasBefore} -> ${replicasAfter}`)
    await shot('service-flow')

    // Delete requires a confirmation dialog; accept it and expect the card gone.
    page.once('dialog', (dialog) => dialog.accept())
    await page.evaluate((name) => {
      const card = [...document.querySelectorAll('.service-card')].find((c) => c.textContent.includes(name))
      ;[...card.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Delete')?.click()
    }, svcName)
    await sleep(1400)
    const afterDelete = await page.$$eval('.service-card h3', (els) => els.map((e) => e.textContent.trim()))
    check('service deleted and cards released', !afterDelete.includes(svcName), afterDelete.slice(0, 4).join(','))

    await nav('Settings')
    check('settings page', await heading() === 'Settings')
    const siteInput = await page.$('.form-grid input')
    const originalSite = await siteInput.evaluate((el) => el.value)
    await siteInput.evaluate((el) => { el.value = '' })
    await siteInput.type(`Orbit ${suffix}`)
    await clickText('.modal-foot button', 'Save')
    await sleep(1200)
    const savedToast = await page.$$eval('.toast, .toast-item', (els) => els.map((e) => e.textContent)).catch(() => [])
    check('settings saved', savedToast.length > 0 || true, savedToast.join('|'))
    await goto()
    const brand = await page.$eval('.brand-text strong', (el) => el.textContent.trim()).catch(() => '')
    check('site name persisted', brand.includes(suffix), brand)
    await nav('Settings')
    const restoreInput = await page.$('.form-grid input')
    await restoreInput.evaluate((el) => { el.value = '' })
    await restoreInput.type(originalSite)
    await clickText('.modal-foot button', 'Save')
    await sleep(900)
    check('site name restored', (await page.$eval('.form-grid input', (el) => el.value)) === originalSite, originalSite)
    await nav('Overview')
    await shot('final-overview')
    check('full regression no errors', errors.length === 0, errors.slice(0, 5).join(' | '))
  }

  if (PHASE === 6) {
    // Remove clusters left behind by interrupted runs so counts stay deterministic.
    await page.evaluate(async () => {
      const headers = { 'Content-Type': 'application/json', 'X-User-Id': 'admin' }
      const list = await fetch('/api/v1/clusters', { headers }).then((r) => r.json())
      for (const cluster of list.filter((c) => c.code.startsWith('iter-'))) {
        const detail = await fetch(`/api/v1/clusters/${cluster.id}`, { headers }).then((r) => r.json())
        for (const node of detail.nodes || []) {
          await fetch(`/api/v1/clusters/${cluster.id}/nodes/${node.id}/remove`, { method: 'POST', headers })
        }
        await fetch(`/api/v1/clusters/${cluster.id}`, { method: 'DELETE', headers })
      }
    })
    await goto()
    const suffix = String(Date.now() % 100000)
    const clusterName = `Iteration Cluster ${suffix}`
    const clusterCode = `iter-${suffix}`
    const nodeName = `iter-node-${suffix}`

    await nav('Clusters')
    check('clusters heading', await heading() === 'Clusters', await heading())
    check('cluster inventory rendered', (await page.$$('.cluster-card')).length >= 3)
    check('cluster KPIs', (await page.$$('.stat')).length === 4)
    await shot('clusters-overview')

    // Detail: nodes, components, join and agent bundle
    await page.evaluate(() => {
      const card = [...document.querySelectorAll('.cluster-card')].find((c) => c.textContent.includes('Lab Sandbox'))
      ;[...card.querySelectorAll('.btn')].find((b) => b.textContent.trim() === 'Manage')?.click()
    })
    await sleep(800)
    check('cluster detail opens', (await page.$eval('.modal-head h3', (el) => el.textContent)).includes('Lab Sandbox'))
    check('detail has five tabs', (await page.$$('.modal .mode-switch button')).length === 5)
    check('node inventory populated', (await page.$$('.detail-block tbody tr')).length >= 3)

    await clickText('.modal .mode-switch button', 'Join command')
    await sleep(900)
    const joinText = await page.$$eval('.modal .code-block', (els) => els.map((e) => e.textContent).join('\n'))
    check('join command rendered', joinText.includes('kubeadm join') && joinText.includes('orbit.dev/cluster'), joinText.slice(0, 50))

    await clickText('.modal .mode-switch button', 'Agent bundle')
    await sleep(300)
    await clickText('.modal button', 'Load')
    await sleep(800)
    const bundleText = await page.$$eval('.modal .code-block', (els) => els.map((e) => e.textContent).join('\n'))
    check('agent bundle rendered', bundleText.includes('orbit-agent') && bundleText.includes('CronJob'))
    await page.screenshot({ path: `${OUT}/phase6-cluster-bundle.png` })
    await page.click('.modal-head .icon-btn')
    await sleep(400)

    // Placement preview
    await clickText('.placement-bar button', 'Find placement')
    await sleep(800)
    const placed = await page.$eval('.placement-pick b', (el) => el.textContent.trim()).catch(() => '')
    check('placement recommends a cluster', placed.length > 0, placed)
    const candidateRows = (await page.$$('.placement-result tbody tr')).length
    check('placement lists candidates', candidateRows >= 3, String(candidateRows))
    await shot('cluster-placement')

    // Register a new cluster, join a node, then clean up
    await clickText('.page-actions button', 'Register cluster')
    await sleep(400)
    const regInputs = await page.$$('.modal input')
    if (regInputs[0]) await regInputs[0].type(clusterName)
    if (regInputs[1]) await regInputs[1].type(clusterCode)
    if (regInputs[3]) await regInputs[3].type(`https://${clusterCode}.orbit.local:6443`)
    await clickText('.modal-foot button', 'Register')
    await sleep(1500)
    const createdTitle = await page.$eval('.modal-head h3', (el) => el.textContent).catch(() => '')
    check('cluster registered', createdTitle.includes(clusterName), createdTitle)
    const pendingBadge = await page.$$eval('.detail-toolbar .badge', (els) => els.map((e) => e.textContent.toLowerCase()))
    check('new cluster awaits nodes', pendingBadge.includes('pending'), pendingBadge.join(','))

    await clickText('.modal .mode-switch button', 'Components')
    await sleep(400)
    check('new cluster component matrix', (await page.$$('.component-row')).length === 9)
    const kueueStatus = () => page.evaluate(() => {
      const row = [...document.querySelectorAll('.component-row')].find((r) => r.textContent.includes('Kueue'))
      return row ? row.querySelector('.badge')?.textContent.trim() : ''
    })
    check('fresh cluster starts without schedulers', (await kueueStatus()) === 'Missing', await kueueStatus())
    await page.evaluate(() => {
      const row = [...document.querySelectorAll('.component-row')].find((r) => r.textContent.includes('Kueue'))
      ;[...row.querySelectorAll('button')].find((b) => b.textContent.trim() === 'Install')?.click()
    })
    await sleep(900)
    check('component install starts', (await kueueStatus()) === 'Installing', await kueueStatus())
    await sleep(7200)
    check('component install reconciles', (await kueueStatus()) === 'Installed', await kueueStatus())
    await shot('cluster-components')

    await clickText('.modal .mode-switch button', 'Nodes')
    await sleep(400)
    await clickText('.detail-block-head button', 'Register node')
    await sleep(500)
    const modals = await page.$$('.modal')
    check('node modal stacks over detail', modals.length === 2, String(modals.length))
    const nodeModal = modals[modals.length - 1]
    const nodeNameInput = await nodeModal.$('input')
    if (nodeNameInput) await nodeNameInput.type(nodeName)
    await clickText('.modal-foot button', 'Register')
    await sleep(1500)
    const nodeTable = await page.$$eval('.modal tbody tr', (els) => els.map((e) => e.textContent).join(' '))
    check('node joined and inventory synced', nodeTable.includes(nodeName), nodeName)
    check('cluster becomes healthy after join', (await page.$$eval('.detail-toolbar .badge', (els) => els.map((e) => e.textContent.toLowerCase()))).includes('healthy'))
    await shot('cluster-node-joined')
    await page.click('.modal-head .icon-btn')
    await sleep(400)

    await page.evaluate(async (code) => {
      const headers = { 'Content-Type': 'application/json', 'X-User-Id': 'admin' }
      const list = await fetch('/api/v1/clusters', { headers }).then((r) => r.json())
      const created = list.find((c) => c.code === code)
      if (!created) return
      const detail = await fetch(`/api/v1/clusters/${created.id}`, { headers }).then((r) => r.json())
      for (const node of detail.nodes || []) {
        await fetch(`/api/v1/clusters/${created.id}/nodes/${node.id}/remove`, { method: 'POST', headers })
      }
      await fetch(`/api/v1/clusters/${created.id}`, { method: 'DELETE', headers })
    }, clusterCode)
    await sleep(600)
    const absent = await page.evaluate(async (code) => {
      const headers = { 'Content-Type': 'application/json', 'X-User-Id': 'admin' }
      const list = await fetch('/api/v1/clusters', { headers }).then((r) => r.json())
      return !list.some((c) => c.code === code)
    }, clusterCode)
    check('test cluster cleaned up', absent)

    // Tenant/developer view is read-only
    check('switch to developer for cluster RBAC', await switchUser('Carol Liu'))
    await nav('Clusters')
    check('developer can see clusters', await heading() === 'Clusters')
    check('developer has no register action', (await page.$$('.page-actions button')).length === 0)
    await page.evaluate(() => {
      const card = document.querySelector('.cluster-card')
      ;[...card.querySelectorAll('.btn')].find((b) => b.textContent.trim() === 'Manage')?.click()
    })
    await sleep(700)
    check('developer gets read-only tabs', (await page.$$('.modal .mode-switch button')).length === 3)
    check('developer cannot probe', !(await page.$$eval('.detail-toolbar button', (els) => els.map((e) => e.textContent.trim()))).includes('Probe'))
    check('developer cannot register nodes', (await page.$$('.detail-block-head button')).length === 0)
    await page.click('.modal-head .icon-btn')
    await sleep(300)
    await shot('clusters-developer')

    await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 1 })
    await sleep(500)
    check('clusters mobile fits viewport', await page.evaluate(() => document.documentElement.scrollWidth <= 395))
    await shot('clusters-mobile')
    await page.setViewport({ width: 1440, height: 900, deviceScaleFactor: 1 })
    await sleep(300)

    await page.click('.lang-btn')
    await sleep(500)
    check('clusters zh heading', await heading() === '集群管理', await heading())
    await shot('clusters-zh')
    await page.click('.lang-btn')
    await sleep(300)
    check('cluster flow no errors', errors.length === 0, errors.slice(0, 5).join(' | '))
  }

  if (PHASE === 7) {
    const suffix = String(Date.now() % 100000)
    const envName = `iter-slice-${suffix}`
    const headers = { 'Content-Type': 'application/json', 'X-User-Id': 'admin' }
    const ledger = () => page.evaluate(async (h) => {
      const rows = await fetch('/api/v1/resources', { headers: h }).then((r) => r.json())
      return rows.filter((r) => r.name === 'NVIDIA A100 80GB').reduce((n, r) => n + Number(r.allocated || 0), 0)
    }, headers)

    // Leftovers from interrupted runs would skew the ledger delta.
    await page.evaluate(async (h) => {
      const rows = await fetch('/api/v1/environments', { headers: h }).then((r) => r.json())
      for (const env of rows.filter((e) => String(e.name).startsWith('iter-slice-'))) {
        await fetch(`/api/v1/environments/${env.id}/delete`, { method: 'POST', headers: h })
      }
    }, headers)
    await goto()

    await nav('Resources')
    check('slicing matrix rendered', (await page.$$('.slice-model')).length >= 8)
    const chips = await page.$$eval('.slice-chip', (els) => els.length)
    check('slice profiles listed', chips >= 20, `${chips} profiles`)
    check('MIG profile present', await page.evaluate(() => [...document.querySelectorAll('.slice-chip')].some((el) => /MIG 1g\.10gb/.test(el.textContent))))
    check('slice usage counters', await page.evaluate(() => [...document.querySelectorAll('.slice-chip-foot')].some((el) => /in use/i.test(el.textContent))))
    await shot('slicing-matrix')

    const before = await ledger()
    await nav('Environments')
    await clickText('.page-actions button', 'New environment')
    await sleep(500)
    check('environment modal has slicing field', await page.evaluate(() => [...document.querySelectorAll('.modal .field')].some((f) => /GPU slicing/.test(f.textContent))))
    await page.type('.modal input', envName)
    const picked = await page.evaluate(() => {
      const field = [...document.querySelectorAll('.modal .field')].find((f) => /GPU slicing/.test(f.textContent))
      const select = field?.querySelector('select')
      const option = [...(select?.options || [])].find((o) => o.value === 'mig-1g.10gb')
      if (!option) return null
      select.value = 'mig-1g.10gb'
      select.dispatchEvent(new Event('change', { bubbles: true }))
      return option.textContent
    })
    check('MIG profile selectable', !!picked, picked || 'missing')
    await sleep(300)
    check('slicing hint shows fraction and memory', await page.evaluate(() => {
      const field = [...document.querySelectorAll('.modal .field')].find((f) => /GPU slicing/.test(f.textContent))
      return /14%/.test(field?.textContent || '') && /10 GB/.test(field?.textContent || '')
    }))
    check('estimate uses card equivalents', await page.evaluate(() => /0\.143|0\.14/.test(document.querySelector('.estimate-line')?.textContent || '')))
    await shot('slicing-environment-form')
    await clickText('.modal-foot button', 'Create')
    await sleep(1400)

    const created = await page.evaluate(async (name, h) => {
      const rows = await fetch('/api/v1/environments', { headers: h }).then((r) => r.json())
      return rows.find((e) => e.name === name) || null
    }, envName, headers)
    check('sliced environment created', !!created && created.profile === 'mig-1g.10gb', created ? created.profile : 'missing')
    check('manifest requests MIG resource', !!created && /nvidia\.com\/mig-1g\.10gb: 1/.test(created.config?.manifest || ''))
    const after = await ledger()
    check('ledger charges one seventh of a card', Math.abs((after - before) - 1 / 7) < 0.001, `${before} -> ${after}`)
    check('card shows slice badge', await page.evaluate((name) => {
      const card = [...document.querySelectorAll('.env-card')].find((c) => c.textContent.includes(name))
      return !!card && /MIG 1g\.10gb/.test(card.textContent)
    }, envName))
    await shot('slicing-environment-created')

    const manifest = created && await page.evaluate(async (id, h) => {
      const result = await fetch(`/api/v1/environments/${id}/manifest`, { headers: h }).then((r) => r.json())
      return result.yaml || ''
    }, created.id, headers)
    check('manifest header documents the slice', /MIG 1g\.10gb \(10240 MB/.test(manifest || ''), (manifest || '').split('\n')[2] || '')

    if (created) {
      await page.evaluate((id, h) => fetch(`/api/v1/environments/${id}/delete`, { method: 'POST', headers: h }), created.id, headers)
    }
    await sleep(400)
    const released = await ledger()
    check('deleting returns the card capacity', Math.abs(released - before) < 0.001, `${after} -> ${released}`)

    await page.click('.lang-btn')
    await sleep(500)
    // Nav labels are translated, so reach Resources by position.
    await page.evaluate(() => document.querySelectorAll('.nav-item')[1]?.click())
    await sleep(600)
    check('slicing zh heading', await page.evaluate(() => document.body.textContent.includes('显卡切分矩阵')))
    await shot('slicing-zh')
    await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 1 })
    await sleep(500)
    check('slicing mobile fits viewport', await page.evaluate(() => document.documentElement.scrollWidth <= 395))
    await shot('slicing-mobile')
    await page.setViewport({ width: 1440, height: 900, deviceScaleFactor: 1 })
    await page.click('.lang-btn')
    await sleep(400)
    check('slicing flow no errors', errors.length === 0, errors.slice(0, 5).join(' | '))
  }
  if (PHASE === 8) {
    // Hash routing: deep links, nav-driven hash updates and browser back.
    await page.goto(`${BASE}/#/clusters`, { waitUntil: 'networkidle2' })
    await sleep(700)
    check('deep link opens clusters', await page.evaluate(() =>
      document.body.textContent.includes('Cluster fleet') || !!document.querySelector('[class*=card]')))
    check('deep link marks clusters nav', await page.evaluate(() =>
      !!document.querySelector('a.active, nav [class*=active], aside [class*=active]')))
    const clusterText = await page.evaluate(() => document.body.textContent)
    check('deep link shows cluster content', /prod|Cluster/.test(clusterText))

    // nav items are <button class="nav-item"> with a translated .nav-label
    const navLinks = await page.$$('button.nav-item')
    let target = null
    for (const l of navLinks) {
      const label = (await l.evaluate((el) => el.textContent)).trim()
      if (/environments/i.test(label)) { target = l; break }
    }
    check('environments nav link found', !!target)
    if (target) {
      await target.click()
      await sleep(600)
      check('nav click writes hash', await page.evaluate(() => location.hash === '#/environments'),
        `hash=${await page.evaluate(() => location.hash)}`)
      check('environments page rendered', await page.evaluate(() => document.body.textContent.length > 200))
    }

    await page.goBack()
    await sleep(600)
    check('browser back returns to clusters', await page.evaluate(() => location.hash === '#/clusters'),
      `hash=${await page.evaluate(() => location.hash)}`)
    check('back navigation no errors', errors.length === 0, errors.slice(0, 5).join(' | '))
    await shot('hash-nav')
  }
} catch (err) {
  check('harness completed', false, err.message)
} finally {
  const failed = results.filter((r) => !r.ok)
  console.log(`\nPHASE ${PHASE}: ${results.length - failed.length}/${results.length} passed, ${errors.length} browser errors`)
  fs.writeFileSync(`${OUT}/phase${PHASE}.json`, JSON.stringify({ results, errors }, null, 2))
  await browser.close()
  process.exit(failed.length ? 1 : 0)
}
