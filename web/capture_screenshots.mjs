// Capture the screenshots used by README.md / README.zh-CN.md.
// Usage: node capture_screenshots.mjs   (server must be running on :8600)
import fs from 'node:fs'
import path from 'node:path'
import puppeteer from 'puppeteer-core'

const BASE = process.env.ORBIT_URL || 'http://127.0.0.1:8600'
const OUT = path.resolve('../docs/screenshots')
fs.mkdirSync(OUT, { recursive: true })

const browser = await puppeteer.launch({
  executablePath: process.env.CHROME_PATH || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  headless: 'new',
  args: ['--no-sandbox', '--disable-gpu'],
})
const page = await browser.newPage()
await page.setViewport({ width: 1440, height: 900, deviceScaleFactor: 1 })
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))

async function goto() {
  await page.goto(BASE, { waitUntil: 'networkidle2' })
  await page.waitForSelector('.shell', { timeout: 15000 })
  await sleep(800)
}
async function nav(label, index) {
  await page.evaluate((text, position) => {
    const items = [...document.querySelectorAll('.nav-item')]
    const el = text ? items.find((n) => n.textContent.trim() === text) : items[position]
    el?.click()
  }, label, index)
  await sleep(700)
}
async function shot(name) {
  await page.screenshot({ path: path.join(OUT, `${name}.png`) })
  console.log('captured', name)
}

await goto()
await shot('01-overview')

await nav('Resources')
await shot('02-resources')
await page.evaluate(() => document.querySelector('.slice-grid')?.scrollIntoView({ block: 'center' }))
await sleep(500)
await shot('03-gpu-slicing')

await nav('Clusters')
await shot('04-clusters')
await page.evaluate(() => {
  const button = [...document.querySelectorAll('.cluster-foot button')].find((b) => /manage/i.test(b.textContent))
  button?.click()
})
await sleep(900)
await page.evaluate(() => [...document.querySelectorAll('.detail-tabs button')].find((b) => /component/i.test(b.textContent))?.click())
await sleep(600)
await shot('05-cluster-components')
await page.click('.modal-head .icon-btn')
await sleep(400)

await nav('Environments')
await shot('06-environments')

await nav('Jobs')
await shot('07-jobs')

await nav('Inference')
await shot('08-inference')

await nav('Billing')
await shot('09-billing')

await nav('Tenants')
await shot('10-tenants')

// Chinese UI (nav labels translate, so address pages by position).
await nav('', 0)
await page.click('.lang-btn')
await sleep(900)
await shot('11-zh-overview')

await page.setViewport({ width: 390, height: 844, deviceScaleFactor: 1 })
await sleep(600)
await shot('12-mobile')
await page.setViewport({ width: 1440, height: 900, deviceScaleFactor: 1 })
await page.click('.lang-btn')
await sleep(600)

await browser.close()
console.log('screenshots written to', OUT)
