/*
 * Copyright 2025 Green-AQI Navigator Team
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 * http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 */


import { MiddlewareConsumer, Module, NestModule, RequestMethod, Logger } from '@nestjs/common';
import { ConfigModule, ConfigService } from '@nestjs/config'; 
import { createProxyMiddleware, fixRequestBody } from 'http-proxy-middleware';

@Module({
  imports: [
    ConfigModule.forRoot({ 
      isGlobal: true,
    }),
  ],
  controllers: [],
  providers: [Logger],
})
export class ApiGatewayModule implements NestModule {
  
  constructor(
    private readonly configService: ConfigService,
    private readonly logger: Logger 
  ) {}

  configure(consumer: MiddlewareConsumer) {
    
    const authTarget = this.configService.get<string>('AUTH_SERVICE_URL');
    const userTarget = this.configService.get<string>('USER_SERVICE_URL');
    const aqiTarget = this.configService.get<string>('AQI_SERVICE_URL');

    // ✅ Proxy cho /auth (Giữ nguyên)
    consumer
      .apply(
        createProxyMiddleware({
          target: authTarget,
          changeOrigin: true,
          xfwd: true, // pass the client IP on (X-Forwarded-For) for rate limiting
          on: { proxyReq: fixRequestBody },
          proxyTimeout: 10000, 
        }),
      )
      .forRoutes({ path: '/auth/*path', method: RequestMethod.ALL });

    // ✅ Proxy cho /users (Giữ nguyên)
    consumer
      .apply(
        createProxyMiddleware({
          target: userTarget,
          changeOrigin: true,
          xfwd: true, // pass the client IP on (X-Forwarded-For) for rate limiting
          on: { proxyReq: fixRequestBody },
          proxyTimeout: 10000, 
        }),
      )
      .forRoutes({ path: '/users/*path', method: RequestMethod.ALL });

    // ✅ Proxy cho /aqi (ĐÃ SỬA)
    consumer
      .apply(
        createProxyMiddleware({
          target: aqiTarget, 
          changeOrigin: true,
          xfwd: true, // pass the client IP on (X-Forwarded-For) for rate limiting
          proxyTimeout: 130000,
          on: {
            proxyReq: (proxyReq, req, res) => {
              this.logger.log(`[GW-PROXY] Đang proxy request: ${req.method} ${req.url} -> ${aqiTarget}${proxyReq.path}`);
              
              // 🚀 FIX: XÓA 'res' KHỎI HÀM NÀY
              fixRequestBody(proxyReq, req);
            },
            proxyRes: (proxyRes, req, res) => {
              this.logger.log(`[GW-PROXY] Nhận phản hồi từ ${aqiTarget}: ${proxyRes.statusCode}`);
            },
            error: (err, req, res) => {
              this.logger.error(`[GW-PROXY] LỖI PROXY: ${err.message}`);
            },
            econnreset: (err, req, res) => {
              this.logger.error(`[GW-PROXY] LỖI ECONNRESET: ${err.message}`);
            },
          },
        }),
      )
      .forRoutes({ path: '/aqi/*path', method: RequestMethod.ALL });
  }
}