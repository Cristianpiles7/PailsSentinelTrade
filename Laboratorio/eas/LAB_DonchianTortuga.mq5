//+------------------------------------------------------------------+
//| LAB_DonchianTortuga.mq5 — EA de LABORATORIO (no se despliega en real)
//| Hipotesis: en divisas, las tendencias largas existen, pero solo se capturan dejando
//| correr las ganadoras. Ruptura del maximo/minimo de N velas (entrada), salida por la
//| ruptura contraria de M velas (M < N) y stop de proteccion a K ATR. Sin objetivo fijo.
//| Diferencia con Keltner (descartada): alli la salida a la media de 20 cortaba las
//| ganadoras a ~0,7 R; aqui la salida es mucho mas lenta.
//| Sin ancla horaria ni simbolo fijo: el mismo .ex5 se prueba en toda la cesta.
//| Sin PST_Control: solo para el Strategy Tester del Laboratorio.
//+------------------------------------------------------------------+
#property copyright "PailsSentinelMT5Trade - Laboratorio"
#property version   "1.00"
#property strict

#include <Trade\Trade.mqh>
#include <PST_V2\PST_RiskManager.mqh>

input group    "--- Estrategia: ruptura de canal de Donchian (estilo tortuga) ---"
input int      InpEntrada       = 55;    // velas del canal de entrada
input int      InpSalida        = 20;    // velas del canal de salida
input group    "--- Riesgo ---"
input int      InpAtrPeriod     = 20;
input double   InpStopMult      = 2.0;   // stop de proteccion en ATR
input double   InpRiskPercent   = 0.5;
input long     InpMagic         = 900301;

CTrade   trade;
int      hAtr;
datetime ultimaVela = 0;

int OnInit()
  {
   trade.SetExpertMagicNumber(InpMagic);
   trade.SetTypeFillingBySymbol(_Symbol);
   hAtr = iATR(_Symbol, PERIOD_CURRENT, InpAtrPeriod);
   if(hAtr == INVALID_HANDLE || InpSalida >= InpEntrada)
      return INIT_PARAMETERS_INCORRECT;
   return INIT_SUCCEEDED;
  }

void OnDeinit(const int reason) { IndicatorRelease(hAtr); }

// Maximo y minimo de las n velas cerradas ANTERIORES a la vela 1 (de la 2 a la n+1)
bool Canal(int n, double &alto, double &bajo)
  {
   int iA = iHighest(_Symbol, PERIOD_CURRENT, MODE_HIGH, n, 2);
   int iB = iLowest(_Symbol, PERIOD_CURRENT, MODE_LOW, n, 2);
   if(iA < 0 || iB < 0) return false;
   alto = iHigh(_Symbol, PERIOD_CURRENT, iA);
   bajo = iLow(_Symbol, PERIOD_CURRENT, iB);
   return true;
  }

ulong MiPosicion()
  {
   for(int i = PositionsTotal() - 1; i >= 0; i--)
     {
      ulong t = PositionGetTicket(i);
      if(t > 0 && PositionGetString(POSITION_SYMBOL) == _Symbol && PositionGetInteger(POSITION_MAGIC) == InpMagic)
         return t;
     }
   return 0;
  }

void OnTick()
  {
   datetime t = iTime(_Symbol, PERIOD_CURRENT, 0);
   if(t == ultimaVela) return;
   ultimaVela = t;
   if(Bars(_Symbol, PERIOD_CURRENT) < InpEntrada + 5) return;

   double c1 = iClose(_Symbol, PERIOD_CURRENT, 1);
   ulong ticket = MiPosicion();
   if(ticket > 0)
     {
      double sa, sb;
      if(!Canal(InpSalida, sa, sb)) return;
      long tipo = PositionGetInteger(POSITION_TYPE);
      if((tipo == POSITION_TYPE_BUY && c1 < sb) || (tipo == POSITION_TYPE_SELL && c1 > sa))
         trade.PositionClose(ticket);
      return;
     }

   double ea, eb, atr[];
   if(!Canal(InpEntrada, ea, eb) || CopyBuffer(hAtr, 0, 1, 1, atr) < 1 || atr[0] <= 0) return;
   bool largo = c1 > ea, corto = c1 < eb;
   if(!largo && !corto) return;

   int    dig  = (int)SymbolInfoInteger(_Symbol, SYMBOL_DIGITS);
   double pt   = SymbolInfoDouble(_Symbol, SYMBOL_POINT);
   double dist = InpStopMult * atr[0];
   double lotes = PST_CalcLotByRisk(_Symbol, InpRiskPercent, dist / pt);
   if(lotes <= 0) return;
   if(largo)
     {
      double ask = SymbolInfoDouble(_Symbol, SYMBOL_ASK);
      trade.Buy(lotes, _Symbol, ask, NormalizeDouble(ask - dist, dig), 0, "LAB_DonchianTortuga");
     }
   else
     {
      double bid = SymbolInfoDouble(_Symbol, SYMBOL_BID);
      trade.Sell(lotes, _Symbol, bid, NormalizeDouble(bid + dist, dig), 0, "LAB_DonchianTortuga");
     }
  }

double OnTester() { return TesterStatistics(STAT_PROFIT_FACTOR); }
