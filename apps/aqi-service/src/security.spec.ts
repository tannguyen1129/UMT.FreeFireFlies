import { plainToInstance } from 'class-transformer';
import { validate } from 'class-validator';
import { hasImageSignature } from './aqi-service.controller';
import { incidentFieldsFromDto, owmIngestionMode } from './aqi-service.service';
import { CreateIncidentDto } from './dto/create-incident.dto';

const body = {
  incident_type_id: 3,
  location: { type: 'Point', coordinates: [106.7, 10.78] },
  description: 'Khói đốt rác',
  image_url: 'https://example.org/uploads/file-1.jpg',
};

describe('incident creation hardening', () => {
  it('copies only citizen fields, ignoring incident_id and staff fields', () => {
    const dto = plainToInstance(CreateIncidentDto, {
      ...body,
      incident_id: '00000000-0000-0000-0000-000000000001',
      assigned_to_user_id: 'someone',
      status: 'resolved',
      reported_by_user_id: 'victim',
    });
    expect(incidentFieldsFromDto(dto, 'reporter')).toEqual({
      incident_type_id: 3,
      location: { type: 'Point', coordinates: [106.7, 10.78] },
      description: 'Khói đốt rác',
      image_url: 'https://example.org/uploads/file-1.jpg',
      reported_by_user_id: 'reporter',
      status: 'pending',
    });
  });

  it('strips undeclared fields under whitelist validation', async () => {
    const dto = plainToInstance(CreateIncidentDto, { ...body, incident_id: 'x' });
    expect(await validate(dto, { whitelist: true })).toEqual([]);
    expect((dto as unknown as Record<string, unknown>).incident_id).toBeUndefined();
  });

  it('rejects non-Point geometry, wrong coordinate arity and javascript: URLs', async () => {
    for (const bad of [
      { ...body, location: { type: 'Polygon', coordinates: [1, 2] } },
      { ...body, location: { type: 'Point', coordinates: [1, 2, 3] } },
      { ...body, image_url: 'javascript:alert(1)' },
    ]) {
      expect((await validate(plainToInstance(CreateIncidentDto, bad))).length).toBeGreaterThan(0);
    }
  });
});

describe('upload signature check', () => {
  it('accepts real image headers', () => {
    expect(hasImageSignature(Buffer.from([0xff, 0xd8, 0xff, 0xe0]), 'image/jpeg')).toBe(true);
    expect(hasImageSignature(Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]), 'image/png')).toBe(true);
    expect(hasImageSignature(Buffer.from('RIFF\0\0\0\0WEBP'), 'image/webp')).toBe(true);
  });

  it('rejects HTML or SVG uploaded with an image mimetype', () => {
    expect(hasImageSignature(Buffer.from('<html><script>'), 'image/jpeg')).toBe(false);
    expect(hasImageSignature(Buffer.from('<svg onload=x>'), 'image/png')).toBe(false);
    expect(hasImageSignature(Buffer.from([0xff, 0xd8, 0xff]), 'image/svg+xml')).toBe(false);
  });
});

describe('OWM ingestion mode', () => {
  it('defaults to collector so aqi-service never duplicates the research collector', () => {
    expect(owmIngestionMode(undefined)).toBe('collector');
    expect(owmIngestionMode(' Standalone ')).toBe('standalone');
    expect(() => owmIngestionMode('both')).toThrow("AQI_OWM_INGESTION");
  });
});
