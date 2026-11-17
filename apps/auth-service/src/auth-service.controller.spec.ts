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


import { Test, TestingModule } from '@nestjs/testing';
import { AuthServiceController } from './auth-service.controller';
import { AuthServiceService } from './auth-service.service';
import { ThrottlerModule } from '@nestjs/throttler';
import { LOGIN_THROTTLE } from './login-throttle';

describe('AuthServiceController', () => {
  let authServiceController: AuthServiceController;

  beforeEach(async () => {
    const app: TestingModule = await Test.createTestingModule({
      imports: [ThrottlerModule.forRoot(LOGIN_THROTTLE)],
      controllers: [AuthServiceController],
      providers: [{ provide: AuthServiceService, useValue: {} }],
    }).compile();

    authServiceController = app.get<AuthServiceController>(AuthServiceController);
  });

  it('should be defined', () => {
    expect(authServiceController).toBeDefined();
  });
});
