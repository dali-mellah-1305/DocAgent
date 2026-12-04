# SmartCity AI — Technical Report

## 1. Introduction

The SmartCity AI project is an innovative initiative designed to improve urban management in the fictional city of Northbridge. It combines traffic sensors, air quality stations and citizen reports into a single platform that helps city services anticipate congestion, pollution peaks and maintenance needs. The platform is developed by a team of six engineers over eighteen months, with a first public release planned for the second year.

## 2. Context and Objectives

Northbridge has 240,000 inhabitants and suffers from recurring traffic jams around its central station. City services currently rely on manual counts and isolated spreadsheets, which makes coordinated decisions slow. The main objectives are to reduce average commuting time by 10 percent, to warn residents of pollution peaks at least two hours in advance, and to give maintenance teams a single list of priority interventions every morning.

## 3. Project Scope

The first release covers the city centre and the three main access roads. It includes the collection of sensor data, a forecasting service for traffic and air quality, a dashboard for city services and a public web page for residents. Parking management, public transport ticketing and video surveillance are explicitly out of scope. Any extension to the suburbs will require a separate decision by the steering committee.

## 4. Data Sources

The platform ingests data from 180 traffic sensors installed at intersections, 12 air quality stations operated by the regional agency, and reports submitted by residents through the existing municipal application. Sensor data arrives every minute, air quality data every fifteen minutes, and citizen reports in real time. All personal data contained in citizen reports is pseudonymised before storage, and raw reports are deleted after thirty days.

## 5. Technical Architecture

The backend is written in Python with the Django framework and exposes a REST API to the dashboard and to the public web page. Data is stored in PostgreSQL with the TimescaleDB extension for time series. The whole platform is hosted in the municipal data centre, and no data leaves the city's infrastructure. To keep the dashboard responsive, every API call must return a response within 200 ms, including calls that request a forecast.

### 5.1 Backend Services

The backend is split into three services: ingestion, forecasting and publication. Each service runs in its own container and communicates through a message queue. Ingestion validates and normalises incoming measurements, publication prepares the aggregated views used by the dashboard and the public page.

## 6. AI Architecture

Forecasts are produced by gradient boosting models retrained every night on the last ninety days of data. A separate model detects anomalies in sensor readings, such as a sensor stuck on the same value. Because the models are large, a forecast computed on demand can take up to 800 ms per request, and this delay is considered acceptable for the dashboard. Forecasts are therefore computed on request rather than in advance.

## 7. Budget and Planning

The total budget of the project is EUR 480,000, of which EUR 300,000 is allocated to development, EUR 120,000 to sensors and hardware, and EUR 60,000 to training and support for city services. The project is organised in three phases: data collection during the first six months, forecasting and dashboard during the following eight months, and public release and stabilisation during the last four months.

## 8. Risks

The main risks identified are the reliability of older traffic sensors, the availability of the regional air quality data feed, and the adoption of the dashboard by city services. Mitigation measures include a sensor replacement budget, a contractual agreement with the regional agency, and a training programme delivered before the dashboard is put into service.
