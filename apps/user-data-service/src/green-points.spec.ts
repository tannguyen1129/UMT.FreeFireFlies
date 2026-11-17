import { HttpException } from '@nestjs/common';
import { plainToInstance } from 'class-transformer';
import { validate } from 'class-validator';
import { AddPointsDto, MAX_POINTS_PER_REQUEST } from './dto/add-points.dto';
import { MAX_POINTS_PER_DAY, UserDataServiceService } from './user-data-service.service';

function service(points = { value: 0 }) {
  const repository = {
    increment: jest.fn(async (_where, _column, amount: number) => {
      points.value += amount;
      return { affected: 1 };
    }),
    findOneBy: jest.fn(async () => ({ greenPoints: points.value })),
  };
  const config = { get: (key: string, fallback?: string) => (key === 'ORION_LD_URL' ? 'http://orion/entities' : fallback) };
  return { svc: new UserDataServiceService(repository as never, {} as never, config as never), repository, points };
}

describe('add-points validation', () => {
  it.each([[0], [-5], [MAX_POINTS_PER_REQUEST + 1], [1.5], ['abc'], [1e9]])('rejects %p', async (value) => {
    expect((await validate(plainToInstance(AddPointsDto, { points: value }))).length).toBeGreaterThan(0);
  });

  it('accepts a bounded integer, also when sent as a numeric string', async () => {
    const dto = plainToInstance(AddPointsDto, { points: '10' });
    expect(await validate(dto)).toEqual([]);
    expect(dto.points).toBe(10);
  });
});

describe('addGreenPoints', () => {
  it('increments atomically and caps the daily total', async () => {
    const { svc, repository, points } = service();
    let granted = 0;
    while (granted < MAX_POINTS_PER_DAY) {
      granted += (await svc.addGreenPoints('u1', MAX_POINTS_PER_REQUEST)).added;
    }
    expect(points.value).toBe(MAX_POINTS_PER_DAY);
    expect(repository.increment).toHaveBeenCalledWith({ user_id: 'u1' }, 'greenPoints', MAX_POINTS_PER_REQUEST);
    await expect(svc.addGreenPoints('u1', 1)).rejects.toBeInstanceOf(HttpException);
    expect((await svc.addGreenPoints('u2', 5)).added).toBe(5);
  });
});
