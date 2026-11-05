import { mkdirSync, writeFileSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { deflateSync } from 'node:zlib'

const projectDir = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const outputDir = resolve(projectDir, 'public', 'icons')

const SAMPLES = 4

function clamp(value, min, max) {
  return Math.min(max, Math.max(min, value))
}

function mix(left, right, t) {
  return [
    Math.round(left[0] + (right[0] - left[0]) * t),
    Math.round(left[1] + (right[1] - left[1]) * t),
    Math.round(left[2] + (right[2] - left[2]) * t),
  ]
}

function arcDistance(x, y, cx, cy, radius, thickness, startAngle, endAngle) {
  const dx = x - cx
  const dy = y - cy
  const angle = (Math.atan2(dy, dx) + Math.PI * 2) % (Math.PI * 2)
  if (angle >= startAngle && angle <= endAngle) {
    return Math.abs(Math.hypot(dx, dy) - radius) - thickness / 2
  }
  const startX = cx + radius * Math.cos(startAngle)
  const startY = cy + radius * Math.sin(startAngle)
  const endX = cx + radius * Math.cos(endAngle)
  const endY = cy + radius * Math.sin(endAngle)
  return (
    Math.min(Math.hypot(x - startX, y - startY), Math.hypot(x - endX, y - endY)) -
    thickness / 2
  )
}

function renderIcon(size, { maskable = false } = {}) {
  const radius = maskable ? 0.285 : 0.345
  const thickness = maskable ? 0.092 : 0.11
  const dotRadius = maskable ? 0.038 : 0.045
  const pixels = Buffer.alloc(size * size * 4)

  const cyan = [34, 211, 238]
  const emerald = [52, 211, 153]
  const dot = [103, 232, 249]

  for (let y = 0; y < size; y += 1) {
    for (let x = 0; x < size; x += 1) {
      let red = 0
      let green = 0
      let blue = 0

      for (let sy = 0; sy < SAMPLES; sy += 1) {
        for (let sx = 0; sx < SAMPLES; sx += 1) {
          const px = ((x + (sx + 0.5) / SAMPLES) / size) * 2 - 1
          const py = ((y + (sy + 0.5) / SAMPLES) / size) * 2 - 1

          // Background: deep vertical gradient with a soft cyan glow.
          const vertical = clamp((py + 1) / 2, 0, 1)
          let color = mix([7, 16, 20], [11, 28, 34], vertical)

          const glowDistance = Math.hypot(px + 0.35, py + 0.45)
          const glow = Math.max(0, 1 - glowDistance / 1.15) ** 2 * 0.32
          color = [
            color[0] + cyan[0] * glow * 0.55,
            color[1] + cyan[1] * glow * 0.55,
            color[2] + cyan[2] * glow * 0.55,
          ]

          const upper = arcDistance(
            px,
            py,
            0,
            0.02,
            radius,
            thickness,
            (200 * Math.PI) / 180,
            (340 * Math.PI) / 180,
          )
          const lower = arcDistance(
            px,
            py,
            0,
            0.02,
            radius,
            thickness,
            (20 * Math.PI) / 180,
            (160 * Math.PI) / 180,
          )
          const arc = Math.min(upper, lower)

          // Halo around the mark.
          const halo = Math.max(0, 1 - Math.max(0, arc) / 0.13) * 0.22
          if (halo > 0) {
            color = [
              color[0] + cyan[0] * halo,
              color[1] + cyan[1] * halo,
              color[2] + cyan[2] * halo,
            ]
          }

          if (arc <= 0) {
            const t = clamp((px + py + 1.5) / 3, 0, 1)
            color = mix(cyan, emerald, t)
          }

          const dotDistance = Math.hypot(px, py - 0.02)
          if (dotDistance <= dotRadius) {
            color = dot
          } else if (dotDistance <= dotRadius + 0.035) {
            const dotHalo = (1 - (dotDistance - dotRadius) / 0.035) * 0.4
            color = [
              color[0] + dot[0] * dotHalo,
              color[1] + dot[1] * dotHalo,
              color[2] + dot[2] * dotHalo,
            ]
          }

          red += clamp(color[0], 0, 255)
          green += clamp(color[1], 0, 255)
          blue += clamp(color[2], 0, 255)
        }
      }

      const samples = SAMPLES * SAMPLES
      const offset = (y * size + x) * 4
      pixels[offset] = Math.round(red / samples)
      pixels[offset + 1] = Math.round(green / samples)
      pixels[offset + 2] = Math.round(blue / samples)
      pixels[offset + 3] = 255
    }
  }

  return encodePng(size, size, pixels)
}

const crcTable = (() => {
  const table = new Uint32Array(256)
  for (let n = 0; n < 256; n += 1) {
    let c = n
    for (let k = 0; k < 8; k += 1) {
      c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1
    }
    table[n] = c >>> 0
  }
  return table
})()

function crc32(buffer) {
  let crc = 0xffffffff
  for (let index = 0; index < buffer.length; index += 1) {
    crc = crcTable[(crc ^ buffer[index]) & 0xff] ^ (crc >>> 8)
  }
  return (crc ^ 0xffffffff) >>> 0
}

function pngChunk(type, data) {
  const length = Buffer.alloc(4)
  length.writeUInt32BE(data.length, 0)
  const typeBuffer = Buffer.from(type, 'ascii')
  const crcBuffer = Buffer.alloc(4)
  crcBuffer.writeUInt32BE(crc32(Buffer.concat([typeBuffer, data])), 0)
  return Buffer.concat([length, typeBuffer, data, crcBuffer])
}

function encodePng(width, height, rgba) {
  const signature = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10])
  const ihdr = Buffer.alloc(13)
  ihdr.writeUInt32BE(width, 0)
  ihdr.writeUInt32BE(height, 4)
  ihdr[8] = 8
  ihdr[9] = 6
  ihdr[10] = 0
  ihdr[11] = 0
  ihdr[12] = 0

  const stride = width * 4
  const raw = Buffer.alloc((stride + 1) * height)
  for (let y = 0; y < height; y += 1) {
    const rowOffset = y * (stride + 1)
    raw[rowOffset] = 0
    rgba.copy(raw, rowOffset + 1, y * stride, (y + 1) * stride)
  }

  return Buffer.concat([
    signature,
    pngChunk('IHDR', ihdr),
    pngChunk('IDAT', deflateSync(raw, { level: 9 })),
    pngChunk('IEND', Buffer.alloc(0)),
  ])
}

mkdirSync(outputDir, { recursive: true })

const targets = [
  { file: 'icon-192.png', size: 192, maskable: false },
  { file: 'icon-512.png', size: 512, maskable: false },
  { file: 'icon-maskable-512.png', size: 512, maskable: true },
  { file: 'apple-touch-icon.png', size: 180, maskable: false },
]

for (const target of targets) {
  const png = renderIcon(target.size, { maskable: target.maskable })
  writeFileSync(resolve(outputDir, target.file), png)
  console.log(`generated ${target.file} (${target.size}x${target.size}, ${png.length} bytes)`)
}
