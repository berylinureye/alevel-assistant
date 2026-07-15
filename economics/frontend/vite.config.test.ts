import type { ConfigEnv, UserConfig } from 'vite'
import { afterEach, describe, expect, it } from 'vitest'

import config from './vite.config'

const originalHost = process.env.ECONOMICS_DEV_HOST

function resolvedConfig(): UserConfig {
  if (typeof config !== 'function') return config
  const result = config({
    command: 'serve',
    mode: 'development',
    isSsrBuild: false,
    isPreview: false,
  } satisfies ConfigEnv)
  if (result instanceof Promise) {
    throw new Error('Economics Vite config unexpectedly became asynchronous.')
  }
  return result
}

describe('Economics Vite development host', () => {
  afterEach(() => {
    if (originalHost === undefined) delete process.env.ECONOMICS_DEV_HOST
    else process.env.ECONOMICS_DEV_HOST = originalHost
  })

  it('binds to localhost by default', () => {
    delete process.env.ECONOMICS_DEV_HOST

    expect(resolvedConfig().server?.host).toBe('127.0.0.1')
  })

  it('allows LAN binding only through an explicit process environment value', () => {
    process.env.ECONOMICS_DEV_HOST = ' 0.0.0.0 '

    expect(resolvedConfig().server?.host).toBe('0.0.0.0')
  })
})
